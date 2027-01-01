import time
import unittest

from jobos.client import describe
from jobos.client.recorder import front

NOW = 1773483330.0  # 2026-03-14 10:15:30 UTC


def status(gate="recording", written=NOW - 3, video="running", audio="running", **capture):
    """A recorder's status file as the supervisor writes it, cut down to what is read here."""
    return {
        "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(written)),
        "video": {"state": video}, "audio": {"state": audio},
        "pruned": {"files": 0, "bytes": 0}, "disk_free_bytes": 50 * 1000 ** 3,
        "capture": dict({"gate": gate, "error": ""}, **capture),
    }


BLOCKED = {"file": "C:\\Users\\jane\\ffmpeg.exe", "judged": True,
           "why": "An Application Control policy has blocked this file"}
GONE = {"file": "/opt/bin/ffmpeg", "judged": False, "why": "No such file or directory"}
"""What a writer says of a program that the system does not start."""


def short_of_room(gate="disk_full", free=1_900_000_000, **more):
    """The same of a recorder that waits for room on the disk."""
    return dict(status(gate, video="no_signal", audio="no_signal"), disk_free_bytes=free,
                disk_full={"least": 2 * 1024 ** 3, "again": 9 * 1024 ** 3 // 4}, **more)


class Runs(unittest.TestCase):
    def test_a_recorder_that_reported_a_moment_ago_runs(self):
        self.assertTrue(describe.runs(status(), NOW))
        self.assertTrue(describe.runs(status("locked", video="idle", audio="idle"), NOW))

    def test_one_that_said_it_stopped_does_not(self):
        self.assertFalse(describe.runs(status(video="stopped", audio="stopped"), NOW))

    def test_one_that_fell_silent_does_not(self):
        self.assertTrue(describe.runs(status(written=NOW - describe.STALE_SECONDS), NOW))
        self.assertFalse(describe.runs(status(written=NOW - describe.STALE_SECONDS - 1), NOW))

    def test_no_status_or_one_without_a_time_is_no_running_recorder(self):
        for found in (None, {}, [], {"written_at": "yesterday"}, {"video": {"state": "running"}}):
            self.assertFalse(describe.runs(found, NOW), found)


class Lines(unittest.TestCase):
    def said(self, found, system="linux"):
        return " ".join(describe.lines(found, NOW, system))

    def test_a_computer_whose_recorder_never_ran_is_told_how_to_start_it(self):
        for found in (None, {}):
            self.assertEqual(describe.lines(found, NOW),
                             ["The recorder has not run yet. Start it with: jobos client run"])

    def test_a_stopped_recorder_says_since_when(self):
        local = time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW - 3))
        self.assertEqual(
            describe.lines(status(video="stopped", audio="stopped"), NOW),
            [f"The recorder is stopped since {local}. Start it with: jobos client run"])

    def test_a_recorder_that_does_not_run_is_started_as_its_caller_says_it_is_started_here(self):
        """Where an entry starts the recorder at login, the command that starts what the
        entry starts is named. `jobos client run` would run a second recorder there, in a
        terminal, beside the one that the entry starts at the next login."""
        never, stopped = None, status(video="stopped", audio="stopped")
        silent = status(written=NOW - 3600)
        for found in (never, stopped, silent):
            [by_hand] = describe.lines(found, NOW, entry=False)
            [at_login] = describe.lines(found, NOW, entry=True)
            self.assertTrue(by_hand.endswith(". Start it with: jobos client run"), by_hand)
            self.assertEqual(at_login, by_hand.replace("jobos client run",
                                                       "jobos client autostart on"))
            self.assertEqual(describe.lines(found, NOW), [by_hand],
                             "a caller that does not say is told what every caller was told")
        self.assertEqual(describe.lines(status(), NOW, entry=True),
                         ["The recorder is recording the screen and the sound."],
                         "a recorder that runs is not told how to start")

    def test_a_recorder_that_fell_silent_is_not_said_to_run(self):
        said = self.said(status(written=NOW - 3600))
        self.assertIn("The recorder is not running", said)
        self.assertIn("did not say that it stopped", said)
        self.assertIn("jobos client run", said)
        self.assertNotIn("recording the screen", said)

    def test_recording_is_said_in_one_sentence(self):
        self.assertEqual(describe.lines(status(), NOW),
                         ["The recorder is recording the screen and the sound."])

    def test_a_microphone_that_is_open_for_calls_alone_is_said_to_be_so(self):
        """Behind the sentence that speaks of the sound, and of a recorder that records alone."""
        found = status()
        found["capture"]["headset"] = True
        self.assertEqual(describe.lines(found, NOW, left_out=["Something is left out."]), [
            "The recorder is recording the screen and the sound.",
            "The microphone of your Bluetooth headphones is open during calls alone, so that music "
            "stays as it is.", "Something is left out."])
        found["capture"]["gate"] = "locked"
        self.assertNotIn("headphones", self.said(found))
        for other in (False, None, "yes"):
            found = status()
            found["capture"]["headset"] = other
            self.assertNotIn("headphones", self.said(found), other)

    def wrote(self, size, **more):
        """The status of a recorder whose writers run, and which tells what the newest files
        of the picture hold."""
        found = status(**more)
        found["video"]["newest_bytes"] = size
        return found

    def test_a_recorder_that_has_written_no_picture_yet_is_not_said_to_record(self):
        """A writer runs from the moment its programs are started, and the first picture may
        be written much later. Until then the newest files of the picture hold nothing."""
        for size in (-1, 0):
            self.assertEqual(
                describe.lines(self.wrote(size), NOW),
                ["The recorder has started, and no picture of the screen has been written "
                 "yet."], size)
        for size in (1, 250_000):
            self.assertEqual(describe.lines(self.wrote(size), NOW),
                             ["The recorder is recording the screen and the sound."], size)

    def test_the_sound_is_not_judged_by_what_it_has_written(self):
        found = self.wrote(250_000)
        found["audio"]["newest_bytes"] = -1
        self.assertEqual(describe.lines(found, NOW),
                         ["The recorder is recording the screen and the sound."])

    def test_a_status_that_tells_no_size_of_the_picture_reads_as_before(self):
        """An older recorder writes no such number."""
        found = status()
        self.assertNotIn("newest_bytes", found["video"])
        self.assertEqual(describe.lines(found, NOW),
                         ["The recorder is recording the screen and the sound."])
        for told in (None, "much"):
            self.assertEqual(describe.lines(self.wrote(told), NOW),
                             ["The recorder is recording the screen and the sound."], told)

    def test_a_picture_that_is_not_written_for_another_reason_is_told_by_that_reason(self):
        self.assertIn("The screen is locked", self.said(self.wrote(-1, gate="locked")))
        said = self.said(self.wrote(-1, video="waiting"))
        self.assertIn("the picture is not being written", said)
        self.assertNotIn("has started", said)
        said = self.said(self.wrote(-1, error="Windows gave no picture of the screen."))
        self.assertIn("no picture of the screen has been written yet. It reports: Windows gave",
                      said)

    def test_a_track_that_is_not_written_is_named(self):
        self.assertIn("the picture is not being written", self.said(status(video="waiting")))
        self.assertIn("the sound is not being written", self.said(status(audio="idle")))
        said = self.said(status(video="waiting", audio="waiting"))
        self.assertIn("the picture and the sound are not being written", said)
        self.assertNotIn("is recording", said)

    def test_a_program_that_the_system_does_not_start_is_named_with_the_systems_words(self):
        for refused, said in (
                (BLOCKED, "Windows does not run C:\\Users\\jane\\ffmpeg.exe: An Application "
                          "Control policy has blocked this file. JobOS tries it again by itself."),
                (GONE, "/opt/bin/ffmpeg cannot be started: No such file or directory. JobOS tries "
                       "it again by itself.")):
            for tracks in (("video",), ("audio",), ("video", "audio")):
                with self.subTest(said=said, tracks=tracks):
                    found = status(**dict.fromkeys(tracks, "waiting"))
                    for track in tracks:
                        found[track]["refused"] = refused
                    first, *rest = describe.lines(found, NOW)
                    self.assertIn("not being written at the moment.", first)
                    self.assertEqual(rest, [said])

    def test_a_report_of_it_that_makes_no_sense_is_passed_over(self):
        """The server reads what another computer has sent."""
        for refused in (None, "ffmpeg", {}, {"file": 7, "why": "x"}, {"file": "x", "why": None}):
            for writer in ({"state": "waiting", "refused": refused}, "waiting"):
                with self.subTest(writer=writer):
                    self.assertIsNone(describe.refusal({"video": writer, "audio": None}))
        self.assertIsNone(describe.refusal(None))

    def test_every_reason_for_not_recording_has_its_sentence(self):
        for gate, word in (("unbound", "paired"), ("paused", "paused"), ("locked", "locked"),
                           ("no_session", "logged in"), ("share_ended", "ended")):
            said = self.said(status(gate, video="idle", audio="idle"))
            self.assertIn("The recorder runs", said, gate)
            self.assertIn(word, said, gate)
            self.assertNotIn("is recording", said, gate)

    def test_a_missing_permission_names_the_command_that_asks_for_it(self):
        on_linux = self.said(status("consent_needed", video="idle", audio="idle"))
        self.assertIn("the desktop has not been allowed to share the screen", on_linux)
        self.assertIn("jobos client allow", on_linux)
        on_a_mac = self.said(status("consent_needed", video="idle", audio="idle"), "darwin")
        self.assertIn("macOS does not let it record the screen", on_a_mac)
        self.assertIn("jobos client allow", on_a_mac)

    def test_a_portal_that_does_not_answer_is_no_missing_permission(self):
        """The permission is there, and the recorder records again by itself."""
        for error in ("the name of an error: Did not receive a reply. Possible causes include: "
                      "the remote application did not send a reply",
                      "the name of an error: Message did not receive a reply (timeout by message "
                      "bus)", "the name of an error: Message recipient disconnected from message "
                              "bus without replying",
                      "the name of an error: Failed to activate service "
                      "'org.freedesktop.portal.Desktop': timed out (service_start_timeout=9ms)"):
            for consent in ("granted", "unknown"):
                with self.subTest(error, consent=consent):
                    found = status("consent_needed", video="idle", audio="idle", portal="error",
                                   consent=consent, error=error)
                    self.assertEqual(describe.lines(found, NOW, "linux"), [
                        "The recorder runs, but the desktop's portal, by which it gets the screen, "
                        "does not answer. It goes on asking by itself.", f"It reports: {error}"])
                    self.assertEqual(describe.word(found, {}, NOW, None, None, "linux"), (
                        "cannot", "The desktop's portal does not answer, and JobOS goes on asking "
                                  "it. Nothing is recorded."))

    def test_every_other_portal_leaves_the_permission_to_the_person(self):
        silent = {"portal": "error", "consent": "granted", "error": "Did not receive a reply."}
        for other in ({"consent": "needed"}, {"consent": "denied"}, {"portal": "closed"},
                      {"error": "the portal holder exited"}, {"error": None}, {"error": ""},
                      {"error": "Failed to activate service 'x': it is not there"}):
            with self.subTest(other):
                found = status("consent_needed", **{**silent, **other})
                self.assertIn("Allow it with: jobos client allow", self.said(found, "linux"))
                self.assertIn("The desktop has not been allowed to share the screen",
                              describe.word(found, {}, NOW, None, None, "linux")[1])

    def test_a_caller_that_names_another_way_to_allow_the_screen_names_that_one_alone(self):
        found = status("consent_needed", video="idle", audio="idle")
        for system, kept in (("darwin", "macOS does not let it record the screen"),
                             ("linux", "the desktop has not been allowed to share the screen")):
            with self.subTest(system):
                self.assertEqual(describe.lines(found, NOW, system, way="Do this."),
                                 [f"The recorder runs, but {kept}. Do this."])
                self.assertEqual(describe.lines(found, NOW, system, way=""),
                                 [f"The recorder runs, but {kept}."])
                self.assertIn("jobos client allow", self.said(found, system))

    def test_a_reason_this_program_does_not_know_is_still_told(self):
        said = self.said(status("eclipse", video="idle", audio="idle"))
        self.assertIn("records nothing", said)
        self.assertIn("eclipse", said)

    def test_a_disk_with_too_little_room_is_said_with_what_brings_the_recording_back(self):
        """Also while the screen is locked or recording is paused: only the person can make room,
        and whoever asks from another computer would wait for the unlocking alone."""
        for gate, paused in (("disk_full", False), ("locked", False), ("consent_needed", False),
                             ("paused", True), ("recording", True), ("paused", False)):
            with self.subTest(gate, paused=paused):
                self.assertEqual(describe.lines(short_of_room(gate), NOW, paused=paused), [
                    "The recorder runs and records nothing, because the disk of its ring has less "
                    "than 2.1 GB free. Make more room on it, and the recorder goes on by itself "
                    "once 2.4 GB are free. What it has recorded stays until the server has it."])
        self.assertIn("because the disk of its ring had less than 2.1 GB free. Make more",
                      self.said(short_of_room(free=2_200_000_000)), "it waits for the rest")
        for odd in (True, "yes", 7, [1]):       # and one without a number is not read further
            self.assertEqual(self.said(dict(status(), disk_full=odd)),
                             "The recorder is recording the screen and the sound.", odd)
        away = dict(short_of_room("ring_away"), ring_away="/disk/ring is not there.")
        self.assertIn("because its ring is not found", self.said(away))
        self.assertNotIn("room", self.said(away))

    def test_a_ring_that_holds_the_room_itself_is_said_with_who_can_empty_it(self):
        """As after weeks without the server. Whoever looks for something to delete finds nothing
        else."""
        def said(video, audio, free):
            return describe.lines(short_of_room(free=free, segments={
                "video_bytes": video, "audio_bytes": audio}), NOW)[1:]

        self.assertEqual(said(16_000_000_000, 2_200_000_000, 1_900_000_000), [
            "Its recordings take 18.2 GB of that disk. They make room once the server has taken "
            "them, or once you delete some of them with `jobos client delete`."])
        missing = 9 * 1024 ** 3 // 4 - 1_900_000_000
        self.assertEqual(len(said(missing - 7, 7, 1_900_000_000)), 1)
        self.assertEqual(said(missing - 8, 7, 1_900_000_000), [],
                         "all of them together would not bring the recording back")

    def test_what_the_recorder_reports_is_passed_on(self):
        said = describe.lines(status(error="Windows gave no picture of the screen."), NOW)
        self.assertEqual(said[1], "It reports: Windows gave no picture of the screen.")

    def test_recordings_that_a_full_ring_has_deleted_are_counted(self):
        found = dict(status(), max_bytes=40 * 1024 ** 3, pruned={"files": 8, "bytes": 3_486_839})
        said = describe.lines(found, NOW)
        self.assertEqual(said[1], "It has deleted 8 recordings (3.5 MB), the oldest each time, "
                                  "because its ring holds 42.9 GB at the most.")
        self.assertEqual(len(describe.lines(status(), NOW)), 1, "nothing is said of none")

    def test_a_recorder_without_a_capture_module_goes_by_its_signal(self):
        found = status()
        del found["capture"]
        found["signal"] = ":0"
        self.assertIn("is recording", self.said(found))
        found["signal"] = ""
        self.assertIn("Nobody is logged in", self.said(found))


class TheWord(unittest.TestCase):
    """The state that the icon shows. A case gives the recorder's status, what was found at the last
    look at the windows and the text of the pause. Each row of the table is held against the rows
    below it as well."""

    STOPPED = ("stopped", "JobOS has stopped. Nothing is recorded.")
    RECORDS = ("recording", "JobOS records the screen and the sound.")
    KEEPASS = {"left_out": ["KeePassXC"], "how": "plain", "error": ""}
    AWAY = "/disk/ring is not there."

    def word(self, found=None, front=None, paused=None, held=True, system="linux"):
        return describe.word(status() if found is None else found, front or {}, NOW, held, paused,
                             system)

    def silent(self, *writers, seconds=61, **more):
        found = status(**more)
        for name in writers:
            found[name].update(state="idle", silent_since=NOW - seconds)
        return found

    def test_the_screen_and_the_sound_are_recorded(self):
        for seen in ({}, {"left_out": [], "how": "cut", "error": ""}):
            self.assertEqual(self.word(front=seen), self.RECORDS)

    def test_that_nothing_is_left_out_anymore_stands_beside_what_is_recorded(self):
        """On GNOME, by the recorder's own report. The menu below has the way back."""
        for why, because in (("off", "GNOME has switched JobOS's extension off"),
                             ("all off", "GNOME has switched all extensions off, and "
                                         "JobOS's with them"),
                             ("missing", "JobOS's extension is gone from GNOME"),
                             ("fails", "JobOS's extension for GNOME gives no answer")):
            found = status(list={"counts": False, "since": int(NOW), "why": why})
            self.assertEqual(self.word(found), (
                "recording", "JobOS records the screen and the sound, your password manager with "
                             f"them: {because}."))
        for said in ({"counts": True}, {"counts": False}, {"counts": False, "why": "another"},
                     "off", None):
            self.assertEqual(self.word(status(list=said)), self.RECORDS, said)

    def test_what_the_system_keeps_from_jobos_is_said_with_what_is_recorded(self):
        for allowed, said in (
                ({"microphone": "denied"},
                 "JobOS records the screen and the sound, without your microphone."),
                ({"microphone": "unknown"},
                 "JobOS records the screen and the sound, without your microphone."),
                ({"screens": [1, 2]}, "JobOS records one of your 2 screens and the sound."),
                ({"microphone": "granted", "screens": [2, 3]},
                 "JobOS records 2 of your 3 screens and the sound."),
                ({"microphone": "denied", "screens": [1, 3]},
                 "JobOS records one of your 3 screens and the sound, without your microphone.")):
            with self.subTest(allowed):
                self.assertEqual(self.word(status(allowed=allowed)), ("recording", said))

    def test_a_report_in_which_nothing_is_kept_from_jobos_or_that_is_damaged(self):
        for allowed in ({}, None, "all", {"microphone": "granted"}, {"screens": [2, 2]},
                        {"screens": [1, 1]}, {"screens": [0, 2]}, {"screens": [1]},
                        {"screens": "1 of 2"}, {"screens": [1, "2"]}, {"microphone": 1}):
            with self.subTest(allowed):
                self.assertEqual(self.word(status(allowed=allowed)), self.RECORDS)

    def test_the_microphone_is_missed_beside_what_is_left_out_as_well(self):
        """On a Mac an application can be left out all day."""
        found = status(allowed={"microphone": "denied", "screens": [1, 2]})
        for how, said in (
                ("cut", "KeePassXC is left out. The rest is recorded, without your microphone."),
                ("part", "A window of KeePassXC can be seen, so the screen with it is not "
                         "recorded. The rest is recorded, without your microphone."),
                ("plain", "A window of KeePassXC can be seen, so no picture is recorded. The "
                          "sound goes on, without your microphone.")):
            with self.subTest(how):
                self.assertEqual(self.word(found, dict(self.KEEPASS, how=how)),
                                 ("left_out", said))

    def test_without_a_recorder_or_a_pairing_it_has_stopped(self):
        for found in (None, {}, status(video="stopped", audio="stopped"), status("unbound"),
                      self.silent("video", gate="unbound")):
            self.assertEqual(self.word(found or {}, self.KEEPASS, paused=""), self.STOPPED)
        self.assertEqual(self.word(held=False), self.STOPPED)
        self.assertEqual(self.word(status(written=NOW - 61), held=None), self.STOPPED)
        self.assertEqual(self.word(status(written=NOW - 60), held=None), self.RECORDS)

    def test_a_pause_is_said_with_its_end(self):
        def clock(at, form="%H:%M"):
            return time.strftime(form, time.localtime(at))

        half_an_hour, days = int(NOW) + 1800, int(NOW) + 3 * 86400
        for paused, how_long in (
                ("", "until you resume it"), ("notes of the person", "until you resume it"),
                ("0123456789abcdef" * 2, "for a deletion"),
                (f"until {half_an_hour} since {int(NOW)}", f"until {clock(half_an_hour)}"),
                (f"until {days} since {int(NOW)}", f"until {clock(days, '%Y-%m-%d %H:%M')}")):
            for found in (status(), status("paused"), status("locked"), status("consent_needed"),
                          dict(status("ring_away"), ring_away=self.AWAY), short_of_room(),
                          self.silent("video")):
                with self.subTest(paused=paused, gate=found["capture"]["gate"]):
                    self.assertEqual(self.word(found, self.KEEPASS, paused), (
                        "paused", f"JobOS is paused {how_long}. Nothing is recorded."))

    def test_a_reason_that_is_no_fault_is_a_pause_as_well(self):
        for gate, said in (
                ("locked", "The recorder runs. The screen is locked, so nothing is recorded."),
                ("dark", "The recorder runs. The screen is off, so nothing is recorded."),
                ("opening", "The recorder runs and is opening the share of the screen that the "
                            "desktop remembers."),
                ("paused", "The recorder runs and has not taken up the end of the pause yet. That "
                           "takes it a few seconds."),
                ("no_meeting", "The recorder runs and waits for a meeting."),
                ("eclipse", "The recorder runs and records nothing (eclipse).")):
            found = dict(self.silent("video", "audio", gate=gate), sentences={
                "no_meeting": "The recorder runs and waits for a meeting."})
            with self.subTest(gate):
                self.assertEqual(self.word(found, self.KEEPASS), ("paused", said))

    def test_a_screen_that_is_not_allowed(self):
        found = self.silent("video", gate="consent_needed")
        for system, missing in (
                ("darwin", "macOS does not let JobOS record the screen"),
                ("linux", "The desktop has not been allowed to share the screen")):
            self.assertEqual(self.word(found, self.KEEPASS, system=system),
                             ("cannot", f"{missing}. Nothing is recorded."))

    def test_a_ring_that_is_not_found(self):
        found = dict(self.silent("video", gate="ring_away"), ring_away=self.AWAY)
        self.assertEqual(self.word(found, self.KEEPASS), (
            "cannot", "The recorder runs and records nothing, because its ring is not found. "
                      + self.AWAY))

    def test_a_disk_with_too_little_room(self):
        for gate in ("disk_full", "locked", "consent_needed", "paused"):
            self.assertEqual(self.word(short_of_room(gate), self.KEEPASS), (
                "cannot", "The disk has less than 2.1 GB free, so nothing is recorded."))
        for free, said in (
                (2 * 1024 ** 3 - 1, "The disk has less than 2.1 GB free, so nothing is recorded."),
                (2 * 1024 ** 3, "Nothing is recorded until the disk has 2.4 GB free.")):
            self.assertEqual(self.word(short_of_room(free=free)), ("cannot", said))
        self.assertIn("ring is not found", self.word(short_of_room(ring_away=self.AWAY))[1])

    def test_what_has_not_been_written_for_a_minute(self):
        for writers, what in ((["video"], "picture is"), (["audio"], "sound is"),
                              (["video", "audio"], "picture and the sound are")):
            with self.subTest(writers):
                self.assertEqual(self.word(self.silent(*writers), self.KEEPASS), (
                    "cannot", f"The recorder runs, but the {what} not being written at the "
                              "moment."))
                self.assertEqual(self.word(self.silent(*writers, seconds=60)), self.RECORDS,
                                 "it begins again after a pause, or its first picture takes long")

    def test_what_is_not_written_because_the_system_does_not_start_its_program(self):
        """The file is called by its name alone, for which a menu and a notification have room."""
        for refused, said in ((BLOCKED, "Windows does not run ffmpeg.exe: An Application Control "
                                        "policy has blocked this file"),
                              (GONE, "ffmpeg cannot be started: No such file or directory")):
            found = self.silent("video", "audio")
            self.assertNotIn(said, self.word(found)[1])
            found["audio"]["refused"] = refused
            self.assertEqual(self.word(found), (
                "cannot", f"The picture and the sound are not recorded. {said}. JobOS tries it "
                          "again by itself."))

    def test_windows_that_nobody_can_tell(self):
        seen = dict(self.KEEPASS, error="access denied")
        self.assertEqual(self.word(front=seen), ("cannot", front.cannot_tell("access denied")))
        for part, said in (({"error": "The list cannot be read."}, "The list cannot be read."),
                           ({"error": ""}, front.cannot_tell("access denied"))):
            self.assertEqual(self.word(status(front=part), seen), ("cannot", said))
        self.assertEqual(self.word(status(front={"error": "It was so."}), self.KEEPASS)[0],
                         "left_out", "the last look is newer than the status")

    def test_an_application_that_is_left_out(self):
        both = ["1Password", "KeePassXC"]
        for names, how, said in (
                (["1Password"], "cut", "1Password is left out. The rest is recorded."),
                (both, "cut", "1Password and KeePassXC are left out. The rest is recorded."),
                (["KeePassXC"], "plain", "A window of KeePassXC can be seen, so no picture is "
                                         "recorded. The sound goes on."),
                (both, "plain", "Windows of 1Password and KeePassXC can be seen, so no picture is "
                                "recorded. The sound goes on.")):
            self.assertEqual(self.word(front={"left_out": names, "how": how, "error": ""}),
                             ("left_out", said))


if __name__ == "__main__":
    unittest.main()
