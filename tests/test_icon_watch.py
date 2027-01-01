"""What the system says when nothing is recorded although the person is at the computer.

The watch reads the files of a home in a temporary directory: a ring with recordings that grow or
do not, the recorder's status, its lock, the flag of a pause and what is said of the windows. The
clock is the test's, and every look of the watch moves it on by a quarter of a minute.
"""

import contextlib
import json
import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths, ring
from jobos.client import describe, leave_out, pairing, run, watch
from jobos.client.recorder import supervisor
from tests import test_recorder_modules_recording as recording

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the beginning of a period
VIDEO, AUDIO = ring.VIDEO, ring.AUDIO
HOUR = 3600

DELETION = "0123456789abcdef" * 2
"""The text of the pause that a deletion has made."""

RING_AWAY = ("The directory that `root` in recorder.json names is not there: /a/volume. Attach the "
             "volume that it is on, or correct the setting.")


NO_ROOM = {"capture": {"gate": "disk_full"}, "disk_free_bytes": 1_900_000_000,
           "disk_full": {"least": 2 * 1024 ** 3, "again": 9 * 1024 ** 3 // 4}}
"""What the status has while the recorder waits for room on its disk."""


def clock(at):
    """A moment as a person at this computer reads it."""
    return time.strftime("%H:%M", time.localtime(at))


class Clock:
    """What one module has as `time`: these functions of the test's, and the rest of the real one.
    Every other module keeps the real one, `subprocess` among them, which waits by it."""

    def __init__(self, **functions):
        vars(self).update(functions)

    def __getattr__(self, name):
        return getattr(time, name)


class Desk(unittest.TestCase):
    """A paired computer whose recorder runs. The words that the watch says are kept in `said`,
    each with the seconds since `T0`."""

    SYSTEM = "darwin"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.dirs = paths.prepare(paths._under(Path(tmp.name)))
        self.root = pairing.ring_dir(self.dirs)
        self.root.mkdir()
        self.flag = pairing.paused_flag(self.dirs)
        files.write_atomic(pairing.paired_flag(self.dirs), "acme\n")
        for change in (mock.patch.dict(os.environ, {"JOBOS_HOME": tmp.name}),
                       # Whether a pause is over is told by the clock of `pairing`.
                       mock.patch.object(pairing, "time", Clock(time=lambda: self.now)),
                       mock.patch.object(supervisor, "LOCK_PAUSE", 0),
                       mock.patch.object(files.os, "fsync")):       # there are many small files
            change.start()
            self.addCleanup(change.stop)
        self.now, self.said, self.lock = T0, [], None
        self.addCleanup(self.ended)
        self.starts()
        self.watch = watch.Watch(self.dirs, self.SYSTEM)

    # The recorder

    def status(self, state="running", **more):
        """The recorder writes its status."""
        writer = {"state": state, "alive": state == "running", "newest_bytes": 5000,
                  "started_at": T0 - 100}
        files.write_json(self.root / "status.json", {
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now)),
            "video": writer, "audio": writer, "capture": {"gate": "recording"}, **more})

    def starts(self):
        """A recorder claims the ring."""
        self.lock = supervisor.claim(self.root)
        self.status()

    def ended(self):
        """The recorder is gone, as one is that was killed: its last status stays as it was."""
        if self.lock is not None:
            self.lock.close()
            self.lock = None

    def stopped(self):
        """The recorder has ended because it was told to."""
        self.status("stopped")
        self.ended()

    def write(self, track, size=40):
        """The recorder writes so many bytes into the newest file of a track, which is a new one
        in every period."""
        path = self.root / ring.segment_name(track, self.now // ring.PERIOD * ring.PERIOD)
        with open(path, "ab") as out:
            out.write((b"" if out.tell() else ring.CLUSTER) + bytes(size))
        os.utime(path, (self.now, self.now))
        return path

    def front(self, **what):
        """What is said of the windows at this moment."""
        files.write_json(self.dirs.state / "front" / "now.json", {
            "at": self.now, "front": {"app": "org.mozilla.firefox", "name": "Firefox"},
            "left_out": [], "since": None, "seen": None, "how": "plain", "error": "", **what})

    # The time

    def look(self, picture=True, sound=True, locked=False, idle=0.0, front=None):
        """A quarter of a minute goes by, in which something is recorded or not, and the watch
        looks. Returns what it says."""
        self.now += watch.LOOK_SECONDS
        for track, written in ((VIDEO, picture), (AUDIO, sound)):
            if written:
                self.write(track)
        if front is not None:
            self.front(**front)
        there = watch.at_the_computer(locked, idle, watch.says_dark(self.dirs, self.now))
        found = self.watch.look(self.now, there)
        if found is not None:
            self.said.append((self.now - T0, found))
        return found

    def passes(self, seconds, **how):
        """So much time goes by. Returns the words that the watch has said in it."""
        before = len(self.said)
        for _ in range(int(seconds / watch.LOOK_SECONDS)):
            self.look(**how)
        return [found for _at, found in self.said[before:]]

    def nothing(self, seconds, **how):
        """So much time goes by in which nothing is recorded."""
        return self.passes(seconds, picture=False, sound=False, **how)

    def seen(self, seconds, *names, how="plain", **more):
        """So much time goes by in which windows of these applications of the list can be seen.
        Returns the words that the watch has said in it."""
        began = self.now + 5
        words = []
        for _ in range(seconds // watch.LOOK_SECONDS):
            words.append(self.look(front={"left_out": list(names), "how": how, "since": began},
                                   **more))
        return [found for found in words if found is not None]


def since(at, what="Nothing", there=", while you were at the computer"):
    """How a text begins."""
    return f"{what} has been recorded since {clock(at)}{there}. "


def on_a_mac(at, what="Nothing"):
    """How it begins there beside a longer reason."""
    return since(at, what, there="")


BY_ITSELF = ("The recorder has ended by itself. Choose Start recording in the menu of the icon, or "
             "run `jobos client autostart on`.")


class NothingIsRecorded(Desk):
    def test_five_minutes_at_the_computer_without_a_recording_are_said_once(self):
        self.assertEqual(self.passes(120), [])
        self.ended()
        self.assertEqual(self.nothing(285), [])
        self.assertEqual(self.nothing(15), [
            ("JobOS is not recording", on_a_mac(T0 + 120) + BY_ITSELF)])
        self.assertEqual(self.nothing(HOUR - 15), [])

    def test_it_is_said_again_after_each_further_hour_at_the_computer(self):
        self.passes(60)
        self.ended()
        self.nothing(3 * HOUR + 300)
        self.assertEqual([at for at, _word in self.said],
                         [360, 360 + HOUR, 360 + 2 * HOUR, 360 + 3 * HOUR])
        self.assertEqual({found for _at, found in self.said},
                         {("JobOS is not recording", on_a_mac(T0 + 60) + BY_ITSELF)})

    def test_an_hour_in_which_nobody_is_there_is_none_of_these(self):
        self.passes(60)
        self.ended()
        self.assertEqual(len(self.nothing(300)), 1)
        self.assertEqual(self.nothing(9 * HOUR, locked=True), [])
        self.assertEqual(self.nothing(HOUR - 15), [])
        self.assertEqual(len(self.nothing(15)), 1)

    def test_nobody_at_the_computer_is_told_nothing(self):
        for how in ({"locked": True}, {"locked": True, "idle": None}, {"idle": 600.0},
                    {"idle": 7200.0}):
            with self.subTest(how):
                self.passes(60)
                self.ended()
                self.assertEqual(self.nothing(2 * HOUR, **how), [])
                self.starts()

    def test_the_time_in_which_the_computer_sleeps_counts_for_nothing(self):
        self.passes(60)
        self.ended()
        self.assertEqual(self.nothing(240), [])
        self.now += 9 * HOUR
        self.assertEqual(self.nothing(45), [])
        self.assertEqual(len(self.nothing(15)), 1)

    def test_somebody_who_comes_back_is_told_after_the_rest_of_the_five_minutes(self):
        self.passes(60)
        self.ended()
        self.assertEqual(self.nothing(180), [])
        self.assertEqual(self.nothing(HOUR, locked=True), [])
        self.assertEqual(self.nothing(105), [])
        self.assertEqual(len(self.nothing(15)), 1)

    def dark(self, *idle, gate="dark"):
        """The recorder says that the screen is dark, at one look for each of these times since the
        last key. Returns what the watch says."""
        words = []
        for seconds in idle:
            self.status(capture={"gate": gate})
            words.append(self.look(picture=False, sound=False, idle=seconds))
        return [found for found in words if found is not None]

    def test_a_screen_that_was_switched_off_is_no_gap(self):
        """Whoever does that has touched the computer a moment before."""
        self.passes(60)
        self.assertEqual(self.dark(*range(0, 1200, watch.LOOK_SECONDS)), [])
        self.assertEqual(self.dark(*[None] * 100), [], "a system that does not tell the time")
        # With another reason the person can still be there, as somebody who reads.
        self.assertEqual(len(self.dark(*[100.0] * 20, gate="opening")), 1)

    def test_who_works_on_is_told_although_the_recorder_takes_the_screen_for_dark(self):
        self.passes(60)
        self.assertEqual(self.dark(*[14.0] * 19), [])
        [found] = self.dark(14.0)
        self.assertEqual(found.title, "JobOS is not recording")
        self.assertIn("The screen is off", found.text)

    def test_that_the_screen_was_dark_counts_no_longer_once_the_recorder_has_ended(self):
        self.passes(60)
        self.dark(0.0)
        self.ended()
        self.assertEqual(len(self.nothing(600, idle=100.0)), 1)

    def test_a_person_who_only_listens_in_a_call_is_at_the_computer(self):
        self.passes(60)
        self.ended()
        for touched in range(15, 300, 15):
            self.assertIsNone(self.look(picture=False, sound=False, idle=float(299 + touched)))
        [found] = self.nothing(15, idle=599.0)
        self.assertEqual(found.title, "JobOS is not recording")

    def test_where_no_way_tells_the_last_key_the_open_screen_says_that_he_is_there(self):
        self.passes(60)
        self.ended()
        self.assertEqual(len(self.nothing(300, idle=None)), 1)

    def test_a_recording_in_between_begins_the_five_minutes_anew(self):
        self.passes(60)
        for _ in range(3):
            self.assertEqual(self.nothing(285), [])
            self.assertIsNone(self.look())

    def test_nothing_is_said_twice_within_an_hour(self):
        """As of a recorder that comes up for a moment and ends again, all the time."""
        self.passes(60)
        for _ in range(26):
            self.passes(15)
            self.nothing(345)
        self.assertEqual([at for at, _word in self.said], [375, 375 + HOUR, 375 + 2 * HOUR])

    def test_a_computer_that_is_not_paired_is_told_nothing(self):
        self.passes(60)
        files.remove(pairing.paired_flag(self.dirs))
        self.ended()
        self.assertEqual(self.nothing(3 * HOUR), [])

    def test_the_time_before_a_pairing_does_not_count_for_it(self):
        self.passes(60)
        self.nothing(240)
        files.remove(pairing.paired_flag(self.dirs))
        self.nothing(60)
        files.write_atomic(pairing.paired_flag(self.dirs), "acme\n")
        self.assertEqual(self.nothing(285), [])
        self.assertEqual(len(self.nothing(15)), 1)

    def test_a_still_screen_and_a_silent_room_are_no_gap(self):
        """Such files grow by some bytes a second, and each period has new ones."""
        self.assertEqual(self.passes(2 * HOUR), [])

    def test_a_gap_begins_with_the_end_of_the_newest_recording(self):
        self.passes(900)
        self.ended()
        [found] = self.nothing(300)
        self.assertIn(f"since {clock(T0 + 900)}.", found.text)

    def test_a_gap_of_some_days_has_the_day_on_which_it_began(self):
        self.passes(60)
        self.ended()
        self.now += 3 * 24 * HOUR
        [found] = self.nothing(300)
        self.assertIn(time.strftime("since %Y-%m-%d,", time.localtime(T0 + 60)), found.text)

    def test_a_moment_is_said_in_one_word(self):
        """A date with a time behind it does not fit into the first line on a Mac, and the end of
        the text then goes. The time alone says it for half a day, also after midnight."""
        def at(month, day, hour, minute=0):
            return time.mktime((2026, month, day, hour, minute, 0, 0, 0, -1))

        for then, now, said in ((at(3, 14, 8), at(3, 14, 21), "08:00"),
                                (at(3, 13, 23, 50), at(3, 14, 0, 30), "23:50"),
                                (at(3, 13, 21), at(3, 14, 8, 59), "21:00"),
                                (at(3, 13, 21), at(3, 14, 9), "yesterday"),
                                (at(2, 28, 1), at(3, 1, 23), "yesterday"),
                                (at(3, 12, 23), at(3, 14, 12), "2026-03-12")):
            with self.subTest(said, now=time.ctime(now)):
                self.assertEqual(watch._moment(then, now), said)

    def test_a_computer_on_which_nothing_was_ever_recorded(self):
        self.ended()
        files.remove(self.root / "status.json")
        self.look(picture=False, sound=False)
        [found] = self.nothing(300)
        self.assertEqual(found, ("JobOS is not recording", (
            "Nothing is recorded. The recorder has not run yet. Choose Start recording in the menu "
            "of the icon, or run `jobos client autostart on`.")))
        self.watch = watch.Watch(self.dirs, "win32")
        self.look(picture=False, sound=False)
        [found] = self.nothing(300)
        self.assertTrue(found.text.startswith("Nothing is recorded, and you are at the computer. "
                                              "The recorder has not run yet. "), found.text)


class WhatCountsAsARecording(Desk):
    def test_the_first_look_has_nothing_to_compare_with(self):
        """The watch begins to look while no recorder runs and the ring has recordings."""
        self.write(VIDEO), self.write(AUDIO)
        self.ended()
        self.look(picture=False, sound=False)
        self.assertEqual(self.nothing(285), [])
        [found] = self.nothing(15)
        self.assertIn(f"since {clock(T0)}.", found.text)

    def test_files_that_hold_no_picture_and_no_sound_are_no_recording(self):
        """A writer that is started again and again leaves one with its header each time."""
        self.passes(60)
        for number in range(20):
            self.now += watch.LOOK_SECONDS
            for track in (VIDEO, AUDIO):
                path = self.root / ring.segment_name(track, self.now)
                path.write_bytes(bytes(500 + number))
                os.utime(path, (self.now, self.now))
            found = self.watch.look(self.now, True)
        self.assertEqual(found.title, "JobOS is not recording")
        self.assertIn(f"since {clock(T0 + 60)}.", found.text)

    def test_a_recording_that_goes_is_none_that_comes(self):
        """The recorder deletes the oldest ones, and a deletion takes the newest too."""
        self.passes(900)
        self.ended()
        held = sorted(self.root.glob("*.mkv"))
        self.assertGreater(len(held), 5)
        for path in held[:5]:
            self.assertEqual(self.nothing(45), [])
            path.unlink()
        self.assertEqual(len(self.nothing(75)), 1)

    def test_a_clock_that_was_set_back_hides_no_recording(self):
        """The files of now have earlier names then than those that are there."""
        self.passes(300)
        self.now -= 6 * HOUR
        self.assertEqual(self.passes(HOUR), [])

    def test_another_ring_is_looked_at_anew(self):
        self.passes(60)
        other = self.dirs.data / "another ring"
        other.mkdir()
        old = other / ring.segment_name(VIDEO, T0 - 86400)
        old.write_bytes(ring.CLUSTER)
        self.ended()
        self.nothing(240)
        files.write_json(self.dirs.config / "recorder.json", {"root": str(other)})
        self.look(picture=False, sound=False)       # neither a recording nor a gap
        self.assertEqual(self.nothing(45), [])
        self.assertEqual(len(self.nothing(15)), 1)

    def test_settings_that_the_system_refuses_stop_no_look(self):
        self.passes(60)
        self.ended()
        with mock.patch.object(pairing, "recorder_dir", side_effect=PermissionError(13, "no")):
            self.assertEqual(len(self.nothing(300)), 1)


class TheReason(Desk):
    def said_after(self, picture=False, sound=False, **how):
        """What is said after five minutes, title and text."""
        self.passes(60)
        [found] = self.passes(300, picture=picture, sound=sound, **how)
        return found

    def running(self, **more):
        """The words of `jobos client status` for a status with these parts."""
        self.now += 60
        self.status(**more)
        status = files.read_json(self.root / "status.json")
        self.now -= 60
        return " ".join(describe.lines(status, self.now, self.SYSTEM, held=True, paused=False))

    def test_macos_does_not_let_jobos_record_the_screen(self):
        self.status(capture={"gate": "consent_needed"})
        self.assertEqual(self.said_after(), ("JobOS is not recording", on_a_mac(T0 + 60) + (
            "macOS does not let JobOS record the screen. Choose Allow it now in the menu of the "
            "icon, or run `jobos client allow`.")))

    def test_a_permission_that_is_lost_is_said_after_one_minute(self):
        """It ends by the person alone, so nobody is served by five."""
        self.passes(60)
        self.status(capture={"gate": "consent_needed"})
        self.assertEqual(self.nothing(watch.LOST_SECONDS - watch.LOOK_SECONDS), [])
        [found] = self.nothing(watch.LOOK_SECONDS)
        self.assertEqual(found.title, "JobOS is not recording")
        self.assertEqual(self.nothing(HOUR - watch.LOOK_SECONDS), [], "and not again for an hour")

    def test_a_portal_that_does_not_answer_for_a_while_is_no_lost_permission(self):
        """After a login that can last for more than a minute, and nobody has to do anything."""
        self.passes(60)
        self.status(capture={
            "gate": "consent_needed", "portal": "error", "consent": "granted",
            "error": "Did not receive a reply."})
        self.assertEqual(self.nothing(watch.GAP_SECONDS - watch.LOOK_SECONDS), [])
        self.assertEqual(len(self.nothing(watch.LOOK_SECONDS)), 1)

    def test_one_that_was_never_given_has_the_time_of_every_gap(self):
        """The setup asks for it at that moment, and the person may be reading the question."""
        self.status(capture={"gate": "consent_needed"})
        self.assertEqual(self.nothing(watch.GAP_SECONDS - watch.LOOK_SECONDS), [])
        self.assertEqual(len(self.nothing(2 * watch.LOOK_SECONDS)), 1)

    def test_what_a_recorder_said_that_is_gone_makes_no_minute_of_it(self):
        self.passes(60)
        self.status(capture={"gate": "consent_needed"})
        self.ended()
        self.now += 100         # by which nobody takes that status for one of this moment
        self.assertEqual(self.nothing(watch.GAP_SECONDS - watch.LOOK_SECONDS), [])
        [found] = self.nothing(watch.LOOK_SECONDS)
        self.assertIn("The recorder has ended by itself.", found.text)

    def test_the_ring_is_not_found(self):
        """What `jobos client status` says of it does not fit into a notification."""
        said = self.running(ring_away=RING_AWAY, capture={"gate": "ring_away"})
        self.assertIn(RING_AWAY, said)
        first = "The recorder runs and records nothing, because its ring is not found."
        self.assertTrue(said.startswith(first))
        self.assertEqual(self.said_after(), ("JobOS is not recording", (
            f"{on_a_mac(T0 + 60)}{first} `jobos client status` says more.")))

    def test_the_disk_has_too_little_room(self):
        self.status(**NO_ROOM)
        self.assertEqual(self.said_after(), ("JobOS is not recording", since(T0 + 60) + (
            "The disk has less than 2.1 GB free. Make more room on it, and JobOS goes on by "
            "itself.")))

    def test_ffmpeg_does_not_start(self):
        said = self.running(video={"state": "waiting"}, audio={"state": "idle"}, capture={
            "gate": "recording", "error": "macOS gave no picture of the screen."})
        first = ("The recorder runs, but the picture and the sound are not being written at the "
                 "moment.")
        self.assertEqual(said, f"{first} It reports: macOS gave no picture of the screen.")
        self.assertEqual(self.said_after(), ("JobOS is not recording", (
            f"{on_a_mac(T0 + 60)}{first} `jobos client status` says more.")))

    def test_a_program_that_the_system_does_not_start_is_the_reason(self):
        refused = {"file": "/Users/jane/bin/ffmpeg", "judged": False, "why": "Bad CPU type"}
        self.running(video={"state": "waiting", "refused": refused}, audio={"state": "waiting"},
                     capture={"gate": "recording"})
        self.assertEqual(self.said_after(), ("JobOS is not recording", since(T0 + 60) + (
            "ffmpeg cannot be started: Bad CPU type. JobOS tries it again by itself.")))

    def test_a_recorder_that_says_it_records_and_writes_nothing_is_noticed(self):
        self.passes(60)
        for _ in range(20):
            self.status()
            self.look(picture=False, sound=False)
        [(_at, found)] = self.said
        self.assertEqual(found, ("JobOS is not recording", on_a_mac(T0 + 60) + (
            "The recorder runs and writes nothing. `jobos client stop` ends it, and `jobos client "
            "autostart on` starts it again.")))

    def test_the_sentence_that_is_not_repeated_then_is_the_one_of_the_status(self):
        self.status()
        status = files.read_json(self.root / "status.json")
        self.assertEqual(describe.lines(status, self.now, self.SYSTEM, held=True)[0],
                         watch.RECORDS)

    def test_a_sound_that_is_not_written_is_noticed_beside_a_picture_that_is(self):
        said = self.running(audio={"state": "idle"})
        self.assertEqual(self.said_after(picture=True), (
            "JobOS is not recording the sound", since(T0 + 60, "No sound") + said))

    def test_a_picture_that_is_not_written_is_noticed_beside_a_sound_that_is(self):
        said = self.running(video={"state": "idle"})
        self.assertEqual(self.said_after(sound=True), (
            "JobOS is not recording the picture", since(T0 + 60, "No picture") + said))

    def test_a_film_that_is_plain_because_jobos_cannot_tell_the_windows_is_no_picture(self):
        """Its file grows, and what is said of the windows has an error in it."""
        front = {"error": "macOS answers nothing"}
        self.assertEqual(self.said_after(picture=True, sound=True, front=front), (
            "JobOS is not recording the picture",
            since(T0 + 60, "No picture") + "`jobos client status` says why."))
        self.watch = watch.Watch(self.dirs, "linux")
        self.assertEqual(self.said_after(picture=True, sound=True, front=front).text, (
            since(T0 + 60 + 300 + 60, "No picture") + (
                "JobOS cannot tell which windows are open (macOS answers nothing), so no picture "
                "is recorded. The sound goes on. `jobos client leave-out` says what is left "
                "out.")))

    def test_what_is_said_of_the_windows_is_where_the_recorders_settings_have_it(self):
        """In the directory that they name as `state_dir`. Once they can no longer be read, what is
        said there is of no moment."""
        said, elsewhere = {"at": 0, "error": "macOS answers nothing"}, self.dirs.data / "elsewhere"
        settings = self.dirs.config / "recorder.json"
        files.write_json(settings, {"state_dir": str(elsewhere)})
        for _ in range(24):
            files.write_json(elsewhere / "front" / "now.json", {**said, "at": self.now + 15})
            self.look()
        self.assertEqual([found.title for _at, found in self.said],
                         ["JobOS is not recording the picture"])
        for text in ("{", '{"state_dir": 5}'):
            with self.subTest(text):
                files.write_atomic(settings, text)
                self.assertEqual(self.passes(2 * HOUR), [])

    def test_where_the_settings_cannot_be_read_it_is_looked_for_at_the_usual_place(self):
        """Damaged ones, and ones that the system refuses. A recorder that runs has read them when
        it started."""
        files.write_atomic(self.dirs.config / "recorder.json", "{")
        refused = PermissionError(13, "Permission denied", "recorder.json")
        for settings in (contextlib.nullcontext(),
                         mock.patch.object(leave_out, "kept_in", side_effect=refused)):
            self.watch = watch.Watch(self.dirs, "darwin")
            with settings:
                found = self.said_after(picture=True, sound=True, front={"error": "no answer"})
            self.assertEqual(found.title, "JobOS is not recording the picture")

    def test_such_an_error_that_is_older_than_thirty_seconds_says_nothing(self):
        self.passes(60)
        self.front(error="macOS answers nothing")
        self.assertEqual(self.passes(HOUR), [])

    def test_what_is_said_of_the_windows_can_be_anything(self):
        for text in ("", "{", "[]", "7", '{"at": "now", "error": "x"}', '{"at": null}',
                     '{"error": "x"}'):
            with self.subTest(text):
                files.write_atomic(self.dirs.state / "front" / "now.json", text)
                self.assertEqual(self.passes(HOUR), [])
        with self.subTest("names that are none"):
            self.assertEqual(self.passes(HOUR, front={"left_out": "1Password"}), [])

    def test_a_deletion_that_pauses_it_for_some_seconds_is_not_said(self):
        self.passes(60)
        files.write_atomic(self.flag, DELETION)
        self.assertEqual(self.nothing(285), [])
        files.remove(self.flag)
        self.assertEqual(self.passes(HOUR), [])

    def test_a_deletion_whose_pause_does_not_end(self):
        """One that the recorder would end is not over while no recorder runs."""
        files.write_atomic(self.flag, DELETION)
        first = describe.PAUSED_FOR_A_DELETION.partition(" The recorder ")[0]
        self.assertEqual(self.said_after().text,
                         f"{since(T0 + 60)}{first} `jobos client status` says more.")
        self.now += HOUR
        self.ended()
        [found] = self.nothing(HOUR)
        self.assertEqual(found.text, on_a_mac(T0 + 60) + BY_ITSELF)

    def test_a_pause_that_is_over_and_that_the_recorder_does_not_let_go_of(self):
        """A recorder of an earlier JobOS knows no pause that ends by itself. After an update it
        can be the one that runs until it is started anew."""
        self.passes(60)
        files.write_atomic(self.flag, f"until {self.now - 60} since {self.now - 360}")
        with mock.patch.object(pairing, "whose_pause", lambda dirs: self.flag.read_text("utf-8")):
            [found] = self.nothing(300)
        self.assertEqual(found.text, since(T0 + 60) + describe.PAUSED)

    def test_a_status_that_cannot_be_read_is_none(self):
        """The lock then tells whether there is a recorder."""
        for text in ("", "{", "[]"):
            for ends, said in ((lambda: None, "The recorder runs and writes nothing."),
                               (self.ended, "The recorder has not run yet.")):
                with self.subTest(text, said=said):
                    self.watch = watch.Watch(self.dirs, self.SYSTEM)
                    files.write_atomic(self.root / "status.json", text)
                    ends()
                    [found] = self.nothing(315)
                    self.assertIn(said, found.text)
            self.lock = supervisor.claim(self.root)


class OneOfTheTwo(Desk):
    """The picture and the sound have a count each."""

    def test_a_recorder_that_ends_between_two_writes_is_missed_as_a_whole(self):
        """The sound was written once more than the picture."""
        self.passes(60)
        self.look(picture=False)
        self.ended()
        [found] = self.nothing(300)
        self.assertEqual((self.said[0][0], found.title), (60 + 300, "JobOS is not recording"))
        self.assertIn(f"since {clock(T0 + 75)}.", found.text)

    def test_what_stops_later_is_said_of_both(self):
        self.passes(60)
        self.passes(120, picture=False)
        self.nothing(180)
        self.nothing(240)
        self.assertEqual([(at, found.title) for at, found in self.said], [
            (360, "JobOS is not recording")])

    def test_the_rest_goes_after_the_one_was_told(self):
        self.passes(60)
        self.passes(420, picture=False)
        self.nothing(HOUR)
        self.assertEqual([(at, found.title) for at, found in self.said], [
            (360, "JobOS is not recording the picture"),
            (780, "JobOS is not recording")])

    def test_what_comes_back_first_makes_no_new_word_of_the_other(self):
        """The writers of a recorder that starts again do not begin in one moment."""
        self.passes(60)
        self.nothing(600)
        self.look(sound=False)
        self.assertEqual(self.passes(HOUR), [])
        self.assertEqual(len(self.said), 1)

    def test_what_begins_a_moment_later_after_a_gap_that_was_not_told_is_not_missing(self):
        """The hour after the first gap keeps the second one from being told. Then the recorder
        begins again, and one of its two writers is the first."""
        for first, title in (("sound", "JobOS is not recording the picture"),
                             ("picture", "JobOS is not recording the sound")):
            with self.subTest(first):
                self.watch, self.said = watch.Watch(self.dirs, self.SYSTEM), []
                self.passes(60)
                self.nothing(300)
                self.passes(60)
                self.assertEqual(self.nothing(600), [])
                now = {"picture": first == "picture", "sound": first == "sound"}
                self.assertIsNone(self.look(**now))
                self.assertEqual(self.passes(60), [])
                self.nothing(600)
                self.assertIsNone(self.look(**now))
                self.assertEqual(self.look(**now).title, title, "it stays away")

    def test_what_stays_away_alone_is_told_after_the_hour(self):
        self.passes(60)
        self.nothing(600)
        self.passes(HOUR, sound=False)
        self.assertEqual([(at, found.title) for at, found in self.said], [
            (360, "JobOS is not recording"),
            (360 + HOUR, "JobOS is not recording the sound")])

    def test_another_gap_within_the_hour_is_told(self):
        """All was missing, came back, and then the sound alone is missing."""
        self.passes(60)
        self.nothing(300)
        self.passes(60)
        self.passes(300, sound=False)
        self.assertEqual([(at, found.title) for at, found in self.said], [
            (360, "JobOS is not recording"), (720, "JobOS is not recording the sound")])


class ADiskWithoutRoom(Desk):
    """The recorder waits for room on its disk and goes on by itself."""

    AGAIN = ("JobOS records again", "The disk has room again.")

    def test_it_is_said_once_and_so_is_that_it_records_again(self):
        self.passes(60)
        self.status(**NO_ROOM)
        self.assertEqual([found.title for found in self.nothing(HOUR)], ["JobOS is not recording"])
        self.status()
        self.assertEqual(self.passes(HOUR), [self.AGAIN])

    def test_who_was_not_told_of_it_is_not_told_that_it_is_over(self):
        self.passes(60)
        self.status(**NO_ROOM)
        self.assertEqual(self.nothing(285), [])
        self.status()
        self.assertEqual(self.passes(HOUR), [])

    def test_the_end_of_another_fault_is_not_said(self):
        self.passes(60)
        for later in ({"capture": {"gate": "consent_needed"}}, NO_ROOM):
            self.status(**later)
            self.assertEqual(len(self.nothing(300)), 1)
            self.nothing(HOUR - 300)
        self.status(capture={"gate": "consent_needed"})
        self.assertEqual(len(self.nothing(300)), 1, "the last word was of the permission")
        self.status()
        self.assertEqual(self.passes(HOUR), [])

    def test_room_that_comes_and_goes_brings_no_word_every_minute(self):
        """Another program writes much on that disk and removes it, all day long. Of the two writers
        now the one and now the other is the first to begin again."""
        for minutes, words in ((1, 0), (4, 0), (10, 2)):
            with self.subTest(minutes=minutes):
                self.watch, self.said = watch.Watch(self.dirs, self.SYSTEM), []
                self.passes(60)
                first = 0
                for _ in range(8 * 60 // (2 * minutes)):
                    self.status(**NO_ROOM)
                    self.nothing(60 * minutes)
                    self.status()
                    self.look(picture=bool(first), sound=not first)
                    self.passes(60 * minutes - 15)
                    first = not first
                self.assertLessEqual(len(self.said), 8 * words, self.said)
                self.assertEqual({found.title for _at, found in self.said},
                                 {"JobOS is not recording", "JobOS records again"} if words
                                 else set())
                told = [at for at, found in self.said if found.title == "JobOS is not recording"]
                self.assertTrue(all(b - a >= HOUR for a, b in zip(told, told[1:])), told)
                self.assertEqual(len(self.said), 2 * len(told))

    def test_a_pairing_that_ends_meanwhile_ends_it_as_well(self):
        self.passes(60)
        self.status(**NO_ROOM)
        self.assertEqual(len(self.nothing(300)), 1)
        files.remove(pairing.paired_flag(self.dirs))
        self.nothing(60)
        files.write_atomic(pairing.paired_flag(self.dirs), "acme\n")
        self.assertEqual(self.passes(HOUR), [])


class Pauses(Desk):
    def pause(self, seconds=None):
        """The person pauses the recording, for so long or without an end."""
        files.write_atomic(self.flag, "" if seconds is None
                           else f"until {self.now + seconds} since {self.now}")

    def test_the_end_of_a_pause_is_said(self):
        self.passes(60)
        self.pause(1800)
        self.assertEqual(self.nothing(1800), [])
        files.remove(self.flag)                     # the recorder has let go of it
        self.assertIsNone(self.look(picture=False, sound=False))
        self.assertEqual(self.look(), ("JobOS records again", "The pause of 30 minutes is over."))
        self.assertEqual(self.passes(HOUR), [])

    def test_the_end_of_each_pause_is_said_also_within_the_hour(self):
        self.passes(60)
        for _ in range(3):
            self.pause(300)
            self.nothing(300)
            files.remove(self.flag)
            self.passes(60)
        self.assertEqual([found.text for _at, found in self.said],
                         ["The pause of 5 minutes is over."] * 3)

    def test_how_long_it_was(self):
        for seconds, said in ((20, "20 seconds"), (60, "1 minute"), (61, "1 minute"),
                              (90, "90 seconds"), (150, "150 seconds"), (899, "15 minutes"),
                              (900, "15 minutes"), (HOUR, "1 hour"), (HOUR + 1, "1 hour"),
                              (5400, "90 minutes"), (2 * HOUR, "2 hours")):
            with self.subTest(seconds):
                self.said.clear()
                self.passes(30)
                self.pause(seconds)
                self.nothing(-(-seconds // 15) * 15)
                files.remove(self.flag)
                self.passes(30)
                self.assertEqual([found.text for _at, found in self.said],
                                 [f"The pause of {said} is over."])

    def test_a_pause_that_the_person_has_ended_is_not_said(self):
        self.passes(60)
        self.pause(1800)
        self.nothing(600)
        files.remove(self.flag)
        self.assertEqual(self.passes(2 * HOUR), [])

    def test_the_end_is_said_once_it_records_again(self):
        """Not to somebody who has locked the screen meanwhile, and not before it is true."""
        self.passes(60)
        self.pause(600)
        self.nothing(300)
        self.nothing(HOUR, locked=True)
        files.remove(self.flag)
        self.assertEqual(self.nothing(HOUR, locked=True), [])
        self.assertEqual(self.look().text, "The pause of 10 minutes is over.")

    def test_a_pause_that_is_over_is_none_while_no_recorder_lets_go_of_it(self):
        """The recorder has ended during the pause. Its flag stays, and the five minutes begin
        with its end."""
        self.passes(60)
        self.pause(900)
        self.nothing(300)
        self.ended()
        self.assertEqual(self.nothing(600 + 270), [])
        [found] = self.nothing(15)
        self.assertEqual(found.text, on_a_mac(T0 + 60) + BY_ITSELF)

    def test_another_pause_takes_the_place_of_one_with_an_end(self):
        self.passes(60)
        for later in (None, 3000):
            with self.subTest(later):
                self.pause(600)
                self.nothing(300)
                self.pause(later)
                self.assertEqual(self.nothing(1200), [])
                files.remove(self.flag)
                self.assertEqual(self.passes(HOUR), [])

    def test_a_pause_made_after_the_end_of_one_leaves_its_end_unsaid(self):
        self.passes(60)
        self.pause(300)
        self.nothing(300)
        self.pause()
        self.nothing(60)
        files.remove(self.flag)
        self.assertEqual(self.passes(HOUR), [])

    def test_the_end_that_was_not_said_yet_is_no_news_after_the_next_pause(self):
        self.passes(60)
        self.pause(300)
        self.nothing(300)
        files.remove(self.flag)
        self.nothing(30)
        self.pause(600)
        self.nothing(300)
        files.remove(self.flag)                     # by the person
        self.assertEqual(self.passes(HOUR), [])

    STILL = "JobOS is still paused"

    def test_a_pause_that_was_forgotten_is_said_after_an_hour_and_then_once_a_day(self):
        self.passes(60)
        self.pause()
        self.assertEqual(self.nothing(HOUR - 15), [])
        text = (f"Nothing has been recorded since {clock(T0 + 60)}. Choose Resume now in the menu "
                "of the icon, or run `jobos client resume`.")
        self.assertEqual(self.nothing(15), [(self.STILL, text)])
        day = time.localtime(self.now)[:3]
        while time.localtime(self.now + 15)[:3] == day:
            self.assertIsNone(self.look(picture=False, sound=False))
        self.assertEqual([found.title for found in self.nothing(12 * HOUR)], [self.STILL])
        self.now += 24 * HOUR
        [found] = self.nothing(12 * HOUR)
        self.assertIn(time.strftime("since %Y-%m-%d.", time.localtime(T0 + 60)), found.text)

    def test_the_night_after_such_a_word_brings_no_other_one_within_the_hour(self):
        """The person works past midnight and was told half an hour before it."""
        midnight = time.mktime((*time.localtime(T0)[:2], time.localtime(T0)[2] + 1,
                                0, 0, 0, 0, 0, -1))
        self.now = midnight - 5400
        self.passes(15)
        self.pause()
        self.nothing(3 * HOUR)
        self.assertEqual([at + T0 - midnight for at, _word in self.said], [-1785, 1815])

    def test_only_time_at_the_computer_makes_a_pause_a_forgotten_one(self):
        self.passes(60)
        self.pause()
        self.assertEqual(self.nothing(5 * HOUR, locked=True), [])
        self.assertEqual(self.nothing(HOUR - 15), [])
        self.assertEqual(len(self.nothing(15)), 1)

    def test_a_later_pause_is_told_on_the_same_day(self):
        self.passes(60)
        self.pause()
        self.nothing(HOUR)
        files.remove(self.flag)
        self.passes(60)
        self.pause()
        self.assertEqual(self.nothing(HOUR - 15), [])
        self.assertEqual(len(self.nothing(15)), 1)

    def test_a_recorder_that_was_told_to_end_is_said_after_an_hour(self):
        self.passes(60)
        self.stopped()
        self.assertEqual(self.nothing(HOUR - 15), [])
        self.assertEqual(self.nothing(15), [("JobOS is still stopped", (
            f"Nothing has been recorded since {clock(T0 + 60)}. Choose Start recording in the "
            "menu of the icon, or run `jobos client autostart on`."))])
        self.assertEqual(self.nothing(6 * HOUR), [])

    def test_one_that_starts_again_is_no_longer_one_that_was_told_to_end(self):
        """It holds the ring before it has written its first status."""
        self.passes(60)
        self.stopped()
        self.nothing(1800)
        self.lock = supervisor.claim(self.root)
        self.assertEqual(self.nothing(285), [])
        self.assertEqual(self.nothing(15), [("JobOS is not recording", on_a_mac(T0 + 60) + (
            "The recorder runs and writes nothing. `jobos client stop` ends it, and `jobos client "
            "autostart on` starts it again."))])

    def test_a_pause_that_goes_on_after_the_recorder_was_stopped_is_one_stretch(self):
        self.passes(60)
        self.pause()
        self.nothing(1800)
        self.stopped()
        [found] = self.nothing(1800)
        self.assertEqual(found.title, self.STILL)

    def test_a_forgotten_pause_on_a_computer_on_which_nothing_was_recorded(self):
        self.pause()
        [found] = self.nothing(HOUR)
        self.assertEqual(found.text, "Nothing is recorded. Choose Resume now in the menu of the "
                                     "icon, or run `jobos client resume`.")

    def test_a_flag_that_cannot_be_read_is_a_pause_that_goes_on(self):
        self.passes(60)
        self.pause()
        with mock.patch.object(pairing, "whose_pause", side_effect=PermissionError(13, "no")):
            self.assertEqual(self.nothing(HOUR - 15), [])
            self.assertEqual([found.title for found in self.nothing(15)], [self.STILL])
            files.remove(self.flag)
            self.assertEqual(self.passes(HOUR), [])
            self.assertEqual(len(self.nothing(300)), 1, "one that is not there is none")


class AWindowOfTheList(Desk):
    """Its picture is plain while a window of an application that is left out can be seen."""

    def test_a_window_of_the_list_that_stays_in_sight_is_said_after_a_quarter_of_an_hour(self):
        self.passes(60)
        self.assertEqual(self.seen(885, "KeePassXC"), [])
        self.assertEqual(self.look(front={"left_out": ["KeePassXC"], "since": T0 + 65}), (
            "JobOS has recorded no picture for 15 minutes",
            "A window of KeePassXC can be seen. Minimize it or close it, and the picture goes "
            "on."))

    def test_it_is_said_once_for_each_stretch_and_not_twice_within_an_hour(self):
        self.passes(60)
        self.assertEqual(len(self.seen(3 * HOUR, "KeePassXC")), 1)
        self.passes(60)
        self.assertEqual(len(self.seen(1800, "KeePassXC")), 1)
        self.passes(60)
        self.assertEqual(self.seen(1770, "KeePassXC"), [])

    def test_several_of_them(self):
        [found] = self.seen(900, "1Password", "KeePassXC", "Signal")
        self.assertEqual(found.text, "Windows of 1Password, KeePassXC and Signal can be seen. "
                                     "Minimize them or close them, and the picture goes on.")

    def test_how_long_there_was_no_picture(self):
        """Longer than he was at the computer, where he was away in between."""
        began = self.now + 5
        for minutes, idle in ((10, 0.0), (20, 900.0), (4.75, 0.0)):
            for _ in range(int(minutes * 4)):
                self.assertIsNone(self.look(
                    idle=idle, front={"left_out": ["KeePassXC"], "since": began}))
        found = self.look(front={"left_out": ["KeePassXC"], "since": began})
        self.assertEqual(found.title, "JobOS has recorded no picture for 35 minutes")

    def test_more_of_them_than_a_person_reads(self):
        [found] = self.seen(900, "1Password", "KeePassXC", "Signal", "Bitwarden")
        self.assertIn("Windows of 1Password, KeePassXC and 2 more can be seen.", found.text)

    def test_a_beginning_that_is_not_told_is_that_of_the_looks(self):
        [found] = self.passes(900, front={"left_out": ["KeePassXC"], "since": None})
        self.assertEqual(found.title, "JobOS has recorded no picture for 15 minutes")

    def test_a_beginning_that_is_later_than_the_looks_counts_for_nothing(self):
        """A program that films can begin anew beside the window and know of no time before that, as
        on a Mac after a change of the screens."""
        [found] = self.passes(900, front={"left_out": ["KeePassXC"], "since": self.now + 840})
        self.assertEqual(found.title, "JobOS has recorded no picture for 15 minutes")

    def test_long_times_are_said_in_hours_where_they_are_whole(self):
        for minutes, words in ((60, "1 hour"), (90, "90 minutes"), (121, "121 minutes")):
            with self.subTest(minutes):
                self.passes(HOUR)
                began = self.now + 900 - 60 * minutes
                [found] = self.passes(900, front={"left_out": ["KeePassXC"], "since": began})
                self.assertEqual(found.title, f"JobOS has recorded no picture for {words}")

    def test_an_application_that_is_cut_out_of_the_film_is_not_said(self):
        self.assertEqual(self.seen(3 * HOUR, "KeePassXC", how="cut"), [])

    def test_nor_is_one_on_one_of_several_screens_while_another_is_recorded(self):
        self.assertEqual(self.seen(3 * HOUR, "KeePassXC", how="part"), [])

    def test_a_window_that_goes_in_time_is_not_said(self):
        for _ in range(5):
            self.assertEqual(self.seen(840, "KeePassXC"), [])
            self.look(front={"left_out": []})

    def test_what_was_said_of_the_windows_long_ago_counts_for_nothing(self):
        self.seen(840, "KeePassXC")
        self.assertEqual(self.passes(HOUR), [])

    def test_beside_a_sound_that_is_missing_both_are_said(self):
        """One after the other, because a person reads one."""
        self.passes(60)
        words = self.seen(930, "KeePassXC", sound=False)
        self.assertEqual([found.title for found in words], [
            "JobOS is not recording the sound", "JobOS has recorded no picture for 15 minutes"])


class NotShown(Desk):
    """The system shows no notification at the time, as Windows does not while a program fills the
    screen. The word is taken back, and said at a later look if it is true then."""

    def refused(self, seconds, **how):
        """So much time goes by, in which no word is shown. Returns those that were given."""
        words = []
        for _ in range(seconds // watch.LOOK_SECONDS):
            if (found := self.look(**how)) is not None:
                words.append(found)
                self.watch.take_back()
        return words

    NOT = {"picture": False, "sound": False}

    def test_what_goes_on_is_said_at_each_look_until_it_is_shown(self):
        self.passes(60)
        self.ended()
        self.assertEqual(self.refused(300, **self.NOT), [
            ("JobOS is not recording", on_a_mac(T0 + 60) + BY_ITSELF)])
        self.assertEqual(len(self.refused(HOUR, **self.NOT)), HOUR // 15)
        self.assertEqual(len(self.nothing(HOUR)), 1, "shown, and the hour counts from there")
        self.assertEqual(len(self.nothing(15)), 1)

    def test_a_word_of_a_later_hour_too(self):
        self.passes(60)
        self.ended()
        self.assertEqual(len(self.nothing(300)), 1)
        self.assertEqual(len(self.refused(HOUR + 30, **self.NOT)), 3)
        self.assertEqual(len(self.nothing(HOUR)), 1)

    def test_what_is_over_by_then_is_not_said(self):
        self.passes(60)
        self.ended()
        self.assertEqual(len(self.refused(600, **self.NOT)), 21)
        self.starts()
        self.assertEqual(self.passes(HOUR), [])

    def test_one_of_the_two_tracks(self):
        self.assertEqual({found.title for found in self.refused(600, picture=False)},
                         {"JobOS is not recording the picture"})
        self.assertEqual([found.title for found in self.nothing(15)], ["JobOS is not recording"])

    def test_the_end_of_a_pause(self):
        self.passes(60)
        for later, said in ((None, 1), (files.remove, 0)):
            files.write_atomic(self.flag, f"until {self.now + 300} since {self.now}")
            self.nothing(300)
            files.remove(self.flag)
            self.assertEqual({found.title for found in self.refused(60)}, {"JobOS records again"})
            if later:
                files.write_atomic(self.flag, "")       # the person pauses it again
                self.nothing(60)
                files.remove(self.flag)
            self.assertEqual(len(self.passes(60)), said)

    def test_that_the_disk_has_room_again(self):
        self.passes(60)
        self.status(**NO_ROOM)
        self.nothing(300)
        self.status()
        self.assertEqual(self.refused(60), [ADiskWithoutRoom.AGAIN] * 4)
        self.assertEqual(self.passes(HOUR), [ADiskWithoutRoom.AGAIN])

    def test_a_disk_without_room_of_which_nobody_was_told(self):
        """The word of it was never shown, so its end is no news either."""
        self.passes(60)
        self.status(**NO_ROOM)
        self.assertEqual(len(self.refused(600, **self.NOT)), 21)
        self.status()
        self.assertEqual(self.passes(HOUR), [])

    def test_a_forgotten_pause_on_each_day(self):
        self.passes(60)
        files.write_atomic(self.flag, "")
        self.assertEqual(len(self.refused(HOUR + 60, **self.NOT)), 5)
        self.assertEqual(len(self.nothing(HOUR)), 1)
        self.now += 24 * HOUR
        self.assertEqual(len(self.refused(60, **self.NOT)), 4)
        self.assertEqual(len(self.nothing(2 * HOUR)), 1)

    def test_a_window_of_the_list(self):
        self.passes(60)
        front = {"left_out": ["KeePassXC"], "since": self.now}
        for _ in range(60):
            self.refused(15, front=front)
        self.assertEqual(self.refused(60, front=front)[-1].title,
                         "JobOS has recorded no picture for 16 minutes")
        self.assertEqual(len(self.passes(HOUR, front=front)), 1)


class ItsSize(Desk):
    """The systems cut a longer notification off, and the end of it says what to do. Every
    word is tried at its longest: with the moment of another day, and with names that have no
    end."""

    ROOM = {"win32": 180, "linux": 255, "darwin": 160}
    NAME = "\N{GRINNING FACE} An application with a long name" * 5
    AWAY = RING_AWAY.replace("/a/volume", "/" + "a directory with a long name/" * 9)

    def setUp(self):
        super().setUp()
        self.moment = "2026-03-14"
        change = mock.patch.object(watch, "_moment", lambda at, now: self.moment)
        change.start()
        self.addCleanup(change.stop)
        self.passes(60)

    def fits(self, found, system="win32"):
        size = [len(text.encode("utf-16-le")) // 2 for text in found]
        self.assertLessEqual(size[0], 63, found)
        self.assertLessEqual(size[1], self.ROOM[system], found)
        return found.text

    def test_each_reason(self):
        sentence = "The recorder's module has a sentence of its own, which has no end" + 9 * " here"
        for system, end, more, front, says in (
                ("darwin", self.ended, {}, None, "`jobos client autostart on`."),
                ("darwin", None, {"capture": {"gate": "consent_needed"}}, None,
                 "`jobos client allow`."),
                ("linux", None, {"capture": {"gate": "consent_needed"}}, None,
                 "jobos client allow"),
                ("darwin", None, {}, None, "starts it again."),
                ("darwin", None, {"ring_away": self.AWAY}, None, "status` says more."),
                *((system, None, {"disk_free_bytes": 0, "disk_full": {
                    "least": 2 * 10 ** 12, "again": 2 * 10 ** 12 + 1}}, None,
                   "less than 2000.0 GB free. Make more room on it, and JobOS goes on by itself.")
                  for system in self.ROOM),
                ("darwin", None, {"capture": {"gate": "locked"}}, None, "nothing is recorded."),
                ("win32", None, {"video": {"state": "idle"}, "audio": {"state": "idle"},
                                 "capture": {"gate": "recording", "error": self.NAME}}, None,
                 "status` says more."),
                ("darwin", None, {"capture": {"gate": "x"}, "sentences": {"x": sentence * 4}},
                 None, "`jobos client status` says why."),
                ("linux", None, {}, {"error": "the desktop answers nothing"}, "what is left out."),
                ("linux", None, {}, {"error": "the desktop says that it has no answer to this "
                                              "now, and the next look has none either"},
                 "is recorded. `jobos client status` says more."),
                ("win32", None, {}, {"error": "Windows answers nothing"},
                 "is recorded. `jobos client status` says more."),
                ("darwin", None, {}, {"error": "macOS answers nothing"},
                 "`jobos client status` says why."),
                ("win32", None, {}, {"error": self.NAME}, "`jobos client status` says why.")):
            with self.subTest(more, system=system, front=front):
                files.remove(self.dirs.state / "front" / "now.json")
                self.status(**more)
                self.watch = watch.Watch(self.dirs, system)
                if end:
                    end()
                self.passes(30)
                self.moment = "yesterday"
                [found] = self.passes(300, picture=front is not None, sound=front is not None,
                                      front=front)
                self.assertIn(says, self.fits(found, system))
                self.assertIn("since yesterday", found.text)
                if end:
                    self.starts()

    def test_what_a_person_on_a_mac_is_to_do_after_some_days(self):
        """The two longest reasons have no room beside a date. `jobos client status` has both."""
        more = "`jobos client status` says more."
        for gate, end, says in (("consent_needed", None, f"record the screen. {more}"),
                                ("recording", None, "starts it again."),
                                ("recording", self.ended, f"has ended by itself. {more}")):
            with self.subTest(says):
                self.status(capture={"gate": gate})
                self.watch = watch.Watch(self.dirs, "darwin")
                self.passes(30)
                if end:
                    end()
                [found] = self.nothing(300)
                self.assertTrue(self.fits(found, "darwin").endswith(says), found.text)

    def test_what_gives_way_where_not_everything_fits(self):
        """First that the person was at the computer, then all of the reason but its first
        sentence, and at last that one too."""
        def said(system, sentence):
            self.status(capture={"gate": "x"}, sentences={"x": sentence})
            self.watch = watch.Watch(self.dirs, system)
            self.look(), self.look()
            return self.fits(self.nothing(300)[0], system)

        whole = "Nothing has been recorded since 2026-03-14, while you were at the computer. "
        less = "Nothing has been recorded since 2026-03-14. "
        more, why = " `jobos client status` says more.", "`jobos client status` says why."
        for system in self.ROOM:
            with self.subTest(system):
                room, gained = self.ROOM[system] - len(whole), len(whole) - len(less)
                for sentence, text in (
                        ("n" * room, whole + "n" * room),
                        ("n" * (room - 2) + "\N{GRINNING FACE}",
                         whole + "n" * (room - 2) + "\N{GRINNING FACE}"),
                        ("n" * (room - 1) + "\N{GRINNING FACE}",
                         less + "n" * (room - 1) + "\N{GRINNING FACE}"),
                        ("n" * (room + gained), less + "n" * (room + gained)),
                        ("n" * (room + gained + 1), whole + why),
                        ("n" * 20 + ". " + "m" * 255, f"{whole}{'n' * 20}.{more}"),
                        ("n" * (room + gained - len(more) - 1) + ". " + "m" * 255,
                         f"{less}{'n' * (room + gained - len(more) - 1)}.{more}"),
                        ("n" * (room + gained - len(more)) + ". " + "m" * 255, whole + why)):
                    self.assertEqual(said(system, sentence), text)

    def test_a_pause_of_a_deletion(self):
        """Its sentence is the longest of all. On Windows it has no room beside a date."""
        whole = describe.PAUSED_FOR_A_DELETION
        less = "Recording is paused for a deletion. `jobos client status` says more."
        files.write_atomic(self.flag, DELETION)
        for system, self.moment, says in (("linux", "2026-03-14", whole),
                                          ("win32", "yesterday", whole),
                                          ("win32", "2026-03-14", less)):
            with self.subTest(self.moment, system=system):
                self.watch = watch.Watch(self.dirs, system)
                self.look(picture=False, sound=False)
                self.assertIn(says, self.fits(self.nothing(300)[0], system))

    def test_what_was_forgotten(self):
        files.write_atomic(self.flag, "")
        self.assertIn("`jobos client resume`.", self.fits(self.nothing(HOUR)[0], "darwin"))
        files.remove(self.flag)
        self.passes(60)
        self.stopped()
        self.assertIn("`jobos client autostart on`.",
                      self.fits(self.nothing(HOUR)[0], "darwin"))

    def test_the_windows_of_the_list(self):
        for names in ([self.NAME], [self.NAME] * 2, [self.NAME] * 3, [self.NAME] * 9):
            with self.subTest(len(names)):
                self.watch = watch.Watch(self.dirs, self.SYSTEM)
                [found] = self.seen(900, *names)
                self.assertIn("\N{HORIZONTAL ELLIPSIS}", self.fits(found))
                self.assertIn("and the picture goes on.", found.text)

    def test_a_name_that_just_fits_is_whole(self):
        [found] = self.seen(900, "n" * 30, "m" * 31)
        self.assertIn(f"Windows of {'n' * 30} and {'m' * 29}\N{HORIZONTAL ELLIPSIS} can be seen.",
                      found.text)


class OnWayland(Desk):
    SYSTEM = "linux"

    def test_the_reason_is_that_of_the_status(self):
        self.status(capture={"gate": "consent_needed"})
        self.passes(60)
        [found] = self.nothing(300)
        self.assertEqual(found.text, since(T0 + 60) + (
            "The recorder runs, but the desktop has not been allowed to share the screen. Allow it "
            "with: jobos client allow"))


class HowARecorderEnds(recording.Case):
    """The status that it leaves tells one that was told to end from one that has failed. Both have
    ended their writers by then."""

    def left(self, end):
        """The states of the two writers that the recorder leaves after the step `end`, and what
        `jobos client status` says of it."""
        children, made = self.launcher(), self.new_ring(capture="fed")
        try:
            self.run_passes(made, lambda: None, lambda: end(made))
        except KeyError:
            pass
        made.lock.close()
        self.assertEqual([child.poll() is None for child in children], [False] * 4)
        status = json.loads(Path(self.cfg["status_path"]).read_text(encoding="utf-8"))
        return ([status[track]["state"] for track in ("video", "audio")],
                describe.lines(status, time.time(), held=False)[0])

    def test_one_that_was_told_to_end_says_so(self):
        states, said = self.left(lambda made: made.signal(signal.SIGTERM, None))
        self.assertEqual(states, ["stopped", "stopped"])
        self.assertIn("The recorder is stopped since", said)

    def test_one_that_fails_does_not_say_that_it_was_told_to(self):
        def fault(made):
            raise KeyError("a fault in the capture module")

        def fault_in_the_upload_loop(made):
            made.failed = made.stop_flag = True

        for end in (fault, fault_in_the_upload_loop):
            with self.subTest(end.__name__):
                states, said = self.left(end)
                self.assertEqual(states, ["no_signal", "no_signal"])
                self.assertIn("it did not say that it stopped", said)

    def test_a_deletion_that_waits_for_the_files_of_one_that_fails_goes_on(self):
        """Its writers have ended, and that is what the deletion waits for."""
        dirs = paths.prepare(paths._under(Path(self.home)))
        flag, root = pairing.paused_flag(dirs), pairing.ring_dir(dirs)
        root.mkdir()
        self.cfg.update(root=str(root), status_path=str(root / "status.json"),
                        pause_path=str(flag))

        def fault(made):
            flag.write_text(DELETION, encoding="utf-8")
            os.utime(flag, (time.time() - 60,) * 2)
            os.utime(root / "status.json", (time.time() - 90,) * 2)
            self.assertFalse(run.closed_for_a_pause(dirs))
            raise KeyError("a fault in the capture module")

        self.left(fault)
        self.assertTrue(run.closed_for_a_pause(dirs))


if __name__ == "__main__":
    unittest.main()
