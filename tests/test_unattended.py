"""How the server knows that nobody is at its own computer (`jobos.server.unattended`): from the
status of the recorder beside it, and from the log of the windows, here and in its own records."""

import os
import threading
import time
import unittest
from unittest import mock

from jobos import files
from jobos.client import describe, front_log, leave_out, pairing
from jobos.server import front, run, text_pass, unattended
from tests.care_records_case import P, T0
from tests.test_fast_words_held import OwnHome, written_at

MAIL = "firefox", "Firefox", None
QUIET = {"state": "running", "alive": True, "quiet_since": T0}
"""What the recorder says of the sound while the others say nothing."""


class Case(OwnHome):
    """The recorder records, nobody else is heard, and the test is four minutes into a period."""

    def setUp(self):
        super().setUp()
        self.now = T0 + 10 * P + 240.0
        self.says()

    def says(self, gate="recording", age=3, audio=QUIET, **more):
        """What the status of the recorder says, which was written `age` seconds ago."""
        ring = pairing.ring_dir(self.dirs)
        ring.mkdir(parents=True, exist_ok=True)
        files.write_json(ring / "status.json", {
            "written_at": written_at(self.now - age), "video": {"state": "running"},
            "audio": audio, "capture": {"gate": gate}, **more})

    @property
    def front(self):
        return leave_out.kept_in(self.dirs) / "front"

    def looks(self, first, last=0, touched=None, tells=True, shown=MAIL):
        """One feeder looks at the windows every second, from `first` to `last`, both in seconds
        from now. The last touch was at `touched`, or goes on for as long as it looks."""
        log = front_log.Log(self.front)
        for second in range(first, last + 1):
            idle = 0.0 if touched is None else float(max(0, second - touched))
            log.look(self.now + second, shown, idle if tells else None)
            log.write()

    def sends(self, count, stay=0):
        """The oldest files of the log go to the server, as the upload loop delivers them. The last
        ones that go `stay` here as well, as they do while somebody still writes them."""
        going = front_log.written(self.front)[:count]
        for place, one in enumerate(going):
            said = front_log.entry(one)
            self.store.front.take(self.client.id, [front.Stretch(
                said["from"], said["to"], said["rows"], said.get("untouched"))])
            if place < len(going) - stay:
                one.path.unlink()

    def clears(self):
        """Nothing is left of the log, neither here nor in the records."""
        for one in front_log.written(self.front):
            one.path.unlink()
        with self.store.transaction() as db:
            db.execute("DELETE FROM touches")

    def nobody(self):
        return unattended.now(self.store, self.dirs)


class TheScreen(Case):
    def test_nobody_is_at_a_screen_that_is_locked_or_dark_and_no_other_word_says_so(self):
        for gate in ("recording", "consent_needed", "ring_away", "disk_full", None,
                     *describe._NOT_RECORDING):
            with self.subTest(gate=gate):
                self.says(gate)
                self.assertEqual(self.nobody(), gate in ("locked", "dark"))

    def test_a_call_behind_a_locked_screen_changes_nothing(self):
        self.says("locked", audio={"state": "running", "quiet_since": None},
                  call={"since": int(self.now) - 60, "ended": None})
        self.assertTrue(self.nobody())

    def test_a_status_that_is_old_says_nothing_of_this_moment(self):
        """The recorder has ended, and nobody knows who is there."""
        self.now = float(T0)
        for age, known in ((0, True), (29, True), (30, False), (3600, False), (-29, True),
                           (-30, False)):
            with self.subTest(age=age):
                self.says("locked", age)
                self.assertEqual(self.nobody(), known)

    def test_without_a_recorder_beside_the_server_nobody_knows_it(self):
        status = pairing.ring_dir(self.dirs) / "status.json"
        for damaged in ("", "[]", "{", '"text"', "{}", '{"capture": {"gate": "locked"}}',
                        '{"written_at": "%s", "capture": []}' % written_at(self.now)):
            with self.subTest(damaged=damaged):
                status.write_text(damaged, encoding="utf-8")
                self.assertFalse(self.nobody())
        status.unlink()
        self.assertFalse(self.nobody())

    def test_a_file_that_the_system_refuses_says_nothing(self):
        self.says("locked")
        with mock.patch.object(files, "read_json", side_effect=PermissionError("refused")):
            self.assertFalse(self.nobody())


class TheKeys(Case):
    def test_nobody_is_there_once_nothing_was_touched_for_five_minutes(self):
        for touched, nobody in ((-299, False), (-300, True), (-3000, True), (-90, False),
                                (None, False)):
            with self.subTest(touched=touched):
                self.clears()
                self.looks(-700, touched=touched)
                self.assertEqual(self.nobody(), nobody)

    def test_a_key_ends_it_at_once(self):
        self.looks(-700, -1, touched=-3000)
        self.assertTrue(self.nobody())
        self.now += 2
        self.looks(-1, 0)
        self.assertFalse(self.nobody())

    def test_a_system_that_does_not_say_it_is_no_empty_chair(self):
        self.looks(-700, touched=-3000, tells=False)
        self.assertFalse(self.nobody())

    def test_so_it_is_on_a_desktop_without_a_window_and_behind_one_that_is_left_out(self):
        for shown in (None, front_log.LEFT_OUT):
            with self.subTest(shown=shown):
                self.clears()
                self.looks(-700, touched=-3000, shown=shown)
                self.assertTrue(self.nobody())

    def test_the_file_before_is_asked_here_or_in_the_records(self):
        """A file goes back to a minute before its beginning and no further. The upload loop takes
        the one before away when the server has it."""
        self.now = T0 + 10 * P + 60.0
        self.says()
        for sent in (0, 1, 2):
            with self.subTest(sent=sent):
                self.clears()
                self.looks(-400, touched=-3000)
                self.assertEqual(len(front_log.written(self.front)), 3)
                self.sends(sent)
                self.assertTrue(self.nobody())

    def test_a_file_before_that_is_nowhere_any_more_leaves_it_open(self):
        self.now = T0 + 10 * P + 60.0
        self.says()
        self.looks(-400, touched=-3000)
        for one in front_log.written(self.front)[:-1]:
            one.path.unlink()
        self.assertFalse(self.nobody())

    def test_one_file_alone_says_it_once_it_is_four_minutes_old(self):
        for seconds, nobody in ((239, False), (240, True)):
            with self.subTest(seconds=seconds):
                self.now = T0 + 10 * P + 10.0 + seconds
                self.says()
                self.clears()
                self.looks(-seconds, touched=-3000)
                self.assertEqual(len(front_log.written(self.front)), 1)
                self.assertEqual(self.nobody(), nobody)

    def test_files_that_are_here_and_in_the_records_say_no_less_than_one_of_the_two(self):
        self.now = T0 + 10 * P + 280.0
        self.says()
        for first, last in ((-400, -150), (-149, -60), (-59, 0)):
            self.looks(first, last, touched=-3000)
        self.assertEqual(len(front_log.written(self.front)), 4)
        self.sends(4, stay=2)
        self.assertTrue(self.nobody())

    def test_a_key_in_the_file_before_counts(self):
        self.now = T0 + 10 * P + 60.0
        self.says()
        self.looks(-400, touched=-200)
        self.assertFalse(self.nobody())
        self.sends(2)
        self.assertFalse(self.nobody())

    def test_a_log_that_nobody_writes_any_more_says_nothing(self):
        for age, known in ((9, True), (10, False), (60, False)):
            with self.subTest(age=age):
                self.clears()
                self.looks(-700, -age, touched=-3000)
                self.assertEqual(self.nobody(), known)

    def test_without_a_log_nobody_knows_it(self):
        self.assertFalse(self.nobody())

    def test_the_log_is_the_one_that_the_recorders_settings_name(self):
        files.write_json(self.dirs.config / "recorder.json", {"state_dir": str(self.tmp / "disk")})
        self.looks(-700, touched=-3000)
        self.assertTrue((self.tmp / "disk" / "front").is_dir())
        self.assertTrue(self.nobody())

    def test_a_file_that_goes_or_is_damaged_meanwhile_is_passed_over(self):
        """The one that goes on says enough by itself here, and the one before is asked too."""
        self.now = T0 + 10 * P + 260.0
        self.says()
        self.looks(-700, touched=-3000)
        earlier = front_log.written(self.front)[-2].path
        changed = earlier.stat()
        earlier.write_text("damaged\n", encoding="utf-8")
        os.utime(earlier, (changed.st_mtime, changed.st_mtime))
        self.assertTrue(self.nobody())
        real = front_log.entry

        def entry(file):
            if file.path == earlier:
                raise FileNotFoundError(2, "No such file or directory")
            return real(file)

        with mock.patch.object(front_log, "entry", entry):
            self.assertTrue(self.nobody())

    def test_a_computer_that_is_not_paired_goes_by_the_files_alone(self):
        pairing.settings_file(self.dirs).unlink()
        self.looks(-700, touched=-3000)
        self.assertTrue(self.nobody())


class TheCall(Case):
    """Whoever only listens in a call touches nothing for a long time."""

    def setUp(self):
        super().setUp()
        self.looks(-700, touched=-3000)

    def test_somebody_is_there_while_a_call_goes_on(self):
        since = int(self.now) - 900
        for call, nobody in (({"since": since, "ended": None}, False),
                             ({"since": since, "ended": since + 60}, True),
                             ({"since": since}, False), ({}, True), ("text", True)):
            with self.subTest(call=call):
                self.says(call=call)
                self.assertEqual(self.nobody(), nobody)

    def test_and_while_the_computer_plays_something(self):
        """A call whose program JobOS does not know, or a film that somebody watches."""
        self.says(audio={"state": "running", "alive": True, "quiet_since": None})
        self.assertFalse(self.nobody())
        self.says(audio={"state": "running", "alive": True, "quiet_since": self.now - 50})
        self.assertTrue(self.nobody())


class TheServer(OwnHome):
    def test_its_reading_asks_the_recorder_of_its_own_home(self):
        real, stop, looked = text_pass.Pass, threading.Event(), []

        def reading(*given, **named):
            looked.append(named["nobody"]())
            return real(*given, **named)

        stop.set()
        self.now = time.time()
        for gate in ("locked", "recording"):
            self.records()
            status = pairing.ring_dir(self.dirs) / "status.json"
            files.write_json(status, {**files.read_json(status), "capture": {"gate": gate}})
            with mock.patch.object(text_pass, "Pass", reading):
                thread = threading.Thread(target=run.serve, args=(self.dirs, "127.0.0.1:0", stop))
                thread.start()
                thread.join(60)
            self.assertFalse(thread.is_alive())
        self.assertEqual(looked, [True, False])


if __name__ == "__main__":
    unittest.main()
