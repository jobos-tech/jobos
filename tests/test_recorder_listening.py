"""The recorder hears in its own files of the sound when the others in a call have fallen silent
(`jobos.client.recorder.listening`), closes the file that is open then, and has it sent."""

import array
import collections
import functools
import json
import os
import random
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import files, ring
from jobos.client import uploader
from jobos.client.recorder import listening
from jobos.client.recorder import supervisor as S
from jobos.server import meetings
from tests import test_recorder_supervisor as recorders
from tests import test_server_meetings as measured
from tests import test_server_play as played

T0 = recorders.T0       # the beginning of a period
SILENCE, COSTS, TALK = 150, 2100, 4000
"""Bytes that a second takes on one side: digital silence, the same while the encoder is in its mode
for speech, and speech. `TheEncoder` measures the first two."""


def size(value):
    """The size of an element, in as few bytes as it needs."""
    length = next(n for n in range(1, 9) if value < (1 << 7 * n) - 1)
    return (1 << 7 * length | value).to_bytes(length, "big")


def element(identifier, content):
    written = identifier.to_bytes((identifier.bit_length() + 7) // 8, "big")
    return written + size(len(content)) + content


GROWS = b"\x01" + b"\xff" * 7
"""The size of an element that is still written: it is not known."""


def head(titles=("far", "near"), scale=1_000_000):
    """What stands in front of the packets, with a track for each title."""
    tracks = b"".join(
        element(listening.TRACK_ENTRY, element(listening.TRACK_NUMBER, bytes([number]))
                + element(0x86, b"A_OPUS") + element(listening.NAME, title.encode()))
        for number, title in enumerate(titles, 1))
    return (element(0x1A45DFA3, element(0x4282, b"matroska")) + b"\x18\x53\x80\x67" + GROWS
            + b"\xec\x01" + (80).to_bytes(7, "big") + bytes(80)     # as ffmpeg leaves room
            + element(listening.INFO, element(listening.TIMESTAMP_SCALE, scale.to_bytes(4, "big")))
            + element(listening.TRACKS, tracks))


def packet(track, at, content, flags=0x80):
    """A block: the packet's track, its time against the cluster's, and the packet."""
    return bytes([0x80 | track]) + at.to_bytes(2, "big", signed=True) + bytes([flags]) + content


@functools.cache
def packets(far, near):
    """The packets of one second: fifty for each side that is there, which take so many bytes in
    all. Those of silence have one size, and those of sound have three."""
    return b"".join(
        element(listening.SIMPLE_BLOCK, packet(
            track, 20 * n, bytes(took // 50 + (took > COSTS and (0, 10, -10, 0, 0)[n % 5]))))
        for n in range(50) for track, took in ((1, far), (2, near)) if took is not None)


def cluster(second, far, near):
    return element(listening.CLUSTER, element(
        listening.TIMESTAMP, (1000 * second).to_bytes(4, "big")) + packets(far, near))


class Ring(unittest.TestCase):
    """A ring in which a call is recorded, second by second. It is heard as the recorder hears it:
    every five seconds, with a new file wherever that is asked for and at each period's end."""

    period = 300

    def setUp(self):
        self.root = self.enterContext(recorders.tempfile.TemporaryDirectory())
        self.listening = listening.Listening(self.period)
        self.t, self.closes = T0, []
        self.begin()

    def begin(self, content=None):
        self.began = self.t
        self.file = os.path.join(self.root, ring.segment_name("a", self.t))
        self.add(head() if content is None else content)

    def add(self, content):
        with open(self.file, "ab") as out:
            out.write(content)

    def look(self):
        self.listening.hear([os.path.join(self.root, name) for name in os.listdir(self.root)])
        if self.listening.close_now(self.t):
            self.closes.append(self.t - T0)
            self.begin()

    def play(self, seconds, far=SILENCE, near=SILENCE):
        for _ in range(seconds):
            self.add(cluster(self.t - self.began, far, near))
            self.t += 1
            if self.t % self.period == 0:
                self.begin()
            if self.t % 5 == 0:
                self.look()

    def says(self):
        """What the status says of the quiet, in seconds from the beginning."""
        said = self.listening.report(self.t)
        return {key: value and value - T0 for key, value in said.items()}


class WhenTheFileIsClosed(Ring):
    def test_when_the_far_side_has_been_quiet_for_45_seconds_after_talk_and_once_more(self):
        self.play(100, far=TALK)
        self.play(190)
        self.assertEqual(self.closes, [145, 210])

    def test_not_again_without_talk_of_the_others_in_between(self):
        self.play(100, far=TALK)
        self.play(500)
        self.play(14, far=TALK)
        self.play(290)
        self.assertEqual(self.closes, [145, 210])
        self.play(15, far=TALK)
        self.play(200)
        self.assertEqual(self.closes, [145, 210, 965, 1030])

    def test_a_short_video_closes_nothing(self):
        self.play(100)
        self.play(14, far=TALK)
        self.play(160)
        self.assertEqual(self.closes, [])

    def test_talk_of_more_than_five_minutes_before_the_quiet_does_not_count(self):
        self.play(12, far=TALK)
        self.play(290)
        self.play(3, far=TALK)      # the fifteenth second, and no more in five minutes than these
        self.play(90)
        self.assertEqual(self.closes, [])

    def test_a_chime_does_not_begin_the_quiet_anew_and_four_loud_seconds_do(self):
        self.play(100, far=TALK)
        self.play(20)
        self.play(3, far=TALK)
        self.play(100)
        self.assertEqual(self.closes, [150, 215])
        self.play(77)
        self.play(100, far=TALK)
        self.play(20)
        self.play(4, far=TALK)
        self.play(70)
        self.assertEqual(self.closes, [150, 215, 470])

    def test_the_second_close_needs_a_quiet_that_goes_on(self):
        self.play(100, far=TALK)
        self.play(60)
        self.play(4, far=TALK)      # too little talk for another first close
        self.play(130)
        self.assertEqual(self.closes, [145])

    def test_a_microphone_that_never_falls_silent_changes_nothing(self):
        self.play(100, far=TALK, near=TALK)
        self.play(190, near=TALK)
        self.assertEqual(self.closes, [145, 210])

    def test_a_click_makes_no_second_loud(self):
        for _ in range(50):
            self.add(element(listening.CLUSTER, element(
                listening.TIMESTAMP, (1000 * (self.t - T0)).to_bytes(4, "big")) + b"".join(
                    element(listening.SIMPLE_BLOCK, packet(1, 20 * n, bytes(3 if n else 100)))
                    for n in range(50))))
            self.t += 1
        self.look()
        self.assertEqual(self.says(), {"quiet_since": 0})

    def test_a_person_who_speaks_alone_closes_nothing(self):
        self.play(280, near=TALK)
        self.assertEqual(self.closes, [])
        self.assertEqual(self.says(), {"quiet_since": 0})

    def test_a_quiet_goes_on_over_the_end_of_a_period(self):
        self.play(280, far=TALK)
        self.play(300)
        self.assertEqual(self.closes, [325, 390])

    def test_a_periods_end_in_a_complete_quiet_is_the_first_close(self):
        self.play(247, far=TALK)
        self.play(300)
        self.assertEqual(self.closes, [365], "at 295 the period was about to end")

    def test_a_periods_end_can_be_the_second_close(self):
        self.play(195, far=TALK)
        self.play(300)
        self.assertEqual(self.closes, [240])

    def test_no_file_is_closed_in_its_first_ten_seconds(self):
        self.play(100, far=TALK)
        self.play(40)
        self.begin()        # as for another microphone
        self.play(100)
        self.assertEqual(self.closes, [150, 215])

    def test_no_file_is_closed_in_the_last_ten_seconds_of_a_period(self):
        for quiet_from, closes in ((240, [285, 350]), (245, [365])):
            with self.subTest(quiet_from=quiet_from):
                self.setUp()
                self.play(quiet_from, far=TALK)
                self.play(250)
                self.assertEqual(self.closes, closes)

    def test_a_second_that_is_not_known_is_no_quiet(self):
        """The writer had ended, and the next one began a file twenty seconds later."""
        self.play(100, far=TALK)
        self.play(20)
        self.t += 20
        self.begin()
        self.play(45)
        self.assertEqual((self.closes, self.says()), ([], {}))
        self.play(105)
        self.assertEqual(self.closes, [190, 255])

    def test_the_seconds_that_the_change_of_files_takes_are_quiet_ones(self):
        self.play(100, far=TALK)
        self.play(20)
        self.t += 5
        self.begin()
        self.play(100)
        self.assertEqual(self.closes, [145, 210])

    def test_the_far_side_has_to_be_heard(self):
        """Its device is gone, and the file goes on with the near side alone."""
        self.play(100, far=TALK)
        self.play(100, far=None)
        self.assertEqual((self.closes, self.says()), ([], {}))


class WhenSilenceCosts(Ring):
    """The encoder stays in its mode for speech after most sounds, until another one takes over."""

    lasting = True

    def setUp(self):
        super().setUp()
        self.speech = False

    def begin(self, content=None):
        super().begin(content)
        if not self.lasting or self.t % self.period:
            self.speech = False         # it was closed early, by new programs

    def play(self, seconds, far=None, near=SILENCE):
        """Without a `far` there is silence, at the price that it has."""
        self.speech = self.speech or far == TALK
        for _ in range(seconds):
            super().play(1, far or (COSTS if self.speech else SILENCE), near)

    def test_it_is_quiet_all_the_same(self):
        self.play(100, far=TALK)
        self.play(190)
        self.assertEqual((self.closes, self.says()), ([145, 210], {"quiet_since": 100}))

    def test_a_chime_is_enough_for_a_new_encoder_which_is_asked_for_once(self):
        self.play(100)
        self.play(2, far=TALK)
        self.play(600)
        self.assertEqual(self.closes, [150])
        self.play(2, far=TALK)
        self.play(20)
        self.play(2, far=TALK)
        self.play(100)
        self.assertEqual(self.closes, [150, 775])

    def test_the_encoder_of_a_writer_that_lasts_goes_on_over_the_end_of_a_period(self):
        for lasting, closes in ((True, [310]), (False, [])):
            with self.subTest(lasting=lasting):
                self.lasting = lasting
                self.setUp()
                self.play(247)
                self.play(2, far=TALK)      # at 295 the period is about to end
                self.play(300)
                self.assertEqual(self.closes, closes)

    def test_an_encoder_that_takes_long_to_begin_is_not_asked_for_again(self):
        self.play(2, far=TALK)
        with mock.patch.object(self, "begin"):
            self.play(80)
        self.assertEqual(self.closes, [50])

    def test_where_a_new_encoder_does_not_help_the_next_one_is_tried_after_an_hour(self):
        """With a device whose silence is constant and not zero, and with a steady tone."""
        for _ in range(3750):
            Ring.play(self, 1, COSTS)
        self.assertEqual(self.closes, [50, 3655])

    def test_the_server_finds_the_meetings_of_a_day(self):
        """At every moment of it. The server takes the commonest size of the far side in a period
        for silence, and asks for six times as much. With one encoder for this whole day it would
        find nothing in it."""
        moments, held = [], []
        for minutes, talk in ((60, False), (30, True), (120, False), (15, True), (75, False)):
            if talk:
                held.append((self.t, self.t + 60 * minutes))
            for minute in range(minutes):
                self.play(30, far=TALK if talk else None, near=None)
                chimes = minute % 25 == 7
                self.play(2, far=TALK if talk or chimes else None, near=None)
                self.play(28, far=TALK if talk else None, near=None)
            moments.append((self.t, list(held)))
        rows = []
        for name in sorted(os.listdir(self.root)):
            file = listening.SoundFile(os.path.join(self.root, name))
            if found := file.more():
                rows.append({"start": file.start, "far": sum(size for _second, size in found),
                             "seconds": found[-1][0] + 1 - file.start})
            file.close()
        for moment, held in moments:
            so_far = [row for row in rows if row["start"] < moment]
            loud = meetings.sounding(so_far, moment)
            self.assertEqual([(first * 300, last * 300 + 300)
                              for first, last in meetings.runs(loud)], held)


class WhatTheStatusSays(Ring):
    def test_since_when_the_far_side_has_been_quiet(self):
        self.play(20, far=TALK)
        self.assertEqual(self.says(), {"quiet_since": None})
        self.play(40)
        self.assertEqual(self.says(), {"quiet_since": None})
        self.play(10)
        self.assertEqual(self.says(), {"quiet_since": 20})
        # For as long as it goes on, also over the files' ends and past what is remembered.
        self.play(700)
        self.assertEqual(self.says(), {"quiet_since": 20})
        self.play(5, far=TALK)
        self.assertEqual(self.says(), {"quiet_since": None})

    def test_nothing_before_45_seconds_are_known_or_more_than_three_were_loud(self):
        self.play(3, far=TALK)
        self.play(32)
        self.assertEqual(self.says(), {})
        self.play(15)
        self.assertEqual(self.says(), {"quiet_since": 3})
        self.setUp()
        self.play(5, far=TALK)
        self.assertEqual(self.says(), {"quiet_since": None})

    def test_nothing_where_the_file_has_stood_still(self):
        self.play(100)
        self.assertEqual(self.says(), {"quiet_since": 0})
        self.t += 11
        self.look()
        self.assertEqual((self.says(), self.closes), ({}, []))


class WhatCannotBeFollowed(Ring):
    def test_it_closes_nothing_and_nothing_is_said_until_the_next_file(self):
        strange = {
            "another title": head(("left", "right")),
            "no title": head().replace(element(listening.NAME, b"near"), b""),
            "no elements": bytes(1000),
            "several packets in a block": head() + element(listening.CLUSTER, element(
                listening.TIMESTAMP, b"\0") + element(
                    listening.SIMPLE_BLOCK, packet(1, 0, bytes(3), flags=0x82))),
            "a size that is not known": head() + b"\x1c\x53\xbb\x6b" + GROWS,
            "a track that was not named": head(("far",)),
        }
        for what, content in strange.items():
            with self.subTest(what):
                self.setUp()
                self.play(100, far=TALK)
                self.t += 1
                self.begin(content)
                self.play(100)
                self.assertTrue(self.listening.file.lost)
                self.assertEqual((self.closes, self.says()), ([], {}))
                self.t += 1
                self.begin()
                self.play(98)       # up to the period's end
                self.play(20)
                self.assertEqual(self.says(), {"quiet_since": 202})

    def test_a_file_that_is_gone_is_passed_over(self):
        self.play(50, far=TALK)
        gone = self.file
        self.listening.hear([gone, os.path.join(self.root, ring.segment_name("a", self.t + 1))])
        self.t += 1
        self.begin()
        os.remove(gone)
        self.play(99)
        self.assertEqual(self.closes, [95])

    def test_only_the_newest_of_the_files_that_were_there_is_read(self):
        for start in (100, 400):
            self.t = T0 + start
            self.begin()
            self.add(cluster(0, TALK, TALK))
        self.listening.hear(os.path.join(self.root, name) for name in os.listdir(self.root))
        self.assertEqual(self.listening.taken, {T0 + 400: (TALK, 70, 90)})


class WhichFileStaysOpen(Ring):
    def setUp(self):
        super().setUp()
        self.listening = listening.Listening(self.period, keeps=True)
        self.addCleanup(self.listening.close)

    def test_one_whose_read_failed_is_opened_again(self):
        """As where the disk that holds the ring was away for a moment."""
        self.play(50, far=TALK)
        self.listening.file.held.close()
        self.listening.file.held = mock.Mock(read=mock.Mock(side_effect=OSError))
        self.play(99)
        self.assertEqual(self.closes, [95])

    def test_none_does_where_nobody_says_when_it_is_to_be_let_go_of(self):
        """The server listens too. It knows of no pause, after which a file can be removed."""
        self.listening = listening.Listening(self.period)
        self.play(100, far=TALK)
        self.assertIsNone(self.listening.file.held)
        self.play(190)
        self.assertEqual(self.closes, [145, 210])


class WhenASideHasLostItsInput(Ring):
    def test_it_is_known_once_it_is_five_seconds_behind_the_other(self):
        """ffmpeg writes on without it, from file to file."""
        for far, near, seconds, known in ((SILENCE, None, 6, True), (None, SILENCE, 6, True),
                                          (SILENCE, None, 5, False), (None, SILENCE, 5, False),
                                          (SILENCE, SILENCE, 100, False)):
            with self.subTest(far=far, near=near, seconds=seconds):
                self.setUp()
                self.play(100)
                self.look()
                self.assertEqual(self.listening.ended, "")
                self.play(seconds, far=far, near=near)
                self.look()
                self.assertEqual(self.listening.ended,
                                 os.path.basename(self.file) if known else "")
                self.t += 1
                self.begin()
                self.play(100)
                self.assertEqual(self.listening.ended, "", "the next file has both")

    def test_it_is_known_in_the_next_file_where_the_present_one_is_too_short_for_it(self):
        self.play(297)
        self.play(3, near=None)
        self.assertEqual(self.listening.ended, "")
        self.play(5, near=None)
        self.assertEqual(self.listening.ended, "")
        self.play(5, near=None)
        self.assertEqual(self.listening.ended, os.path.basename(self.file))

    def test_a_side_that_begins_later_has_lost_nothing(self):
        """A microphone can take two seconds to give its first sound."""
        self.play(3, near=None)
        self.play(97)
        self.look()
        self.assertEqual(self.listening.ended, "")

    def test_a_file_that_cannot_be_followed_says_nothing_of_its_sides(self):
        self.play(200, near=None)
        self.add(bytes(100))
        self.play(100)
        self.assertEqual(self.listening.ended, "")

    def test_nor_does_one_without_a_packet(self):
        self.look()
        self.t += 20
        self.begin()
        self.play(5)
        self.assertEqual((self.listening.file.path, self.listening.ended), (self.file, ""))


class WhatIsRead(unittest.TestCase):
    def read(self, content, pieces=()):
        """The bytes of the far side by the second of the file, which grows at these places."""
        path = os.path.join(self.enterContext(recorders.tempfile.TemporaryDirectory()),
                            ring.segment_name("a", T0))
        file, took = listening.SoundFile(path), collections.Counter()
        for begin, end in zip([0, *pieces], [*pieces, len(content)]):
            with open(path, "ab") as out:
                out.write(content[begin:end])
            for second, count in file.more():
                took[second - T0] += count
        file.close()
        self.assertFalse(file.lost)
        return dict(took)

    def test_a_file_that_grows_inside_an_element_is_counted_as_when_read_whole(self):
        content = head() + b"".join(cluster(n, 100 * n, SILENCE) for n in range(20))
        whole = self.read(content)
        self.assertEqual(whole, {n: 100 * n for n in range(20)})
        rolls = random.Random(6)
        self.assertEqual(self.read(content, sorted(rolls.sample(range(len(content)), 300))), whole)
        self.assertEqual(self.read(content[:700], range(1, 700)), self.read(content[:700]))

    def test_all_that_was_added_is_read_however_much_it_is(self):
        self.assertEqual(self.read(head() + b"".join(cluster(n, 9000, 9000) for n in range(300))),
                         {n: 9000 for n in range(300)})

    def test_the_sides_are_told_by_their_titles_and_not_by_their_order(self):
        self.assertEqual(self.read(head(("near", "far")) + cluster(0, 5000, 200)), {0: 200})

    def test_the_seconds_count_from_the_first_packet_in_the_unit_that_the_file_names(self):
        """A cluster can name its unit, and a packet's time can lie before that of its cluster."""
        content = head(scale=500_000) + element(listening.CLUSTER, (
            element(listening.TIMESTAMP, (9000).to_bytes(4, "big"))
            + element(listening.SIMPLE_BLOCK, packet(2, -1000, bytes(1)))
            + element(listening.SIMPLE_BLOCK, packet(1, 999, bytes(20)))
            + element(listening.SIMPLE_BLOCK, packet(1, 1000, bytes(30)))))
        self.assertEqual(self.read(content), {0: 20, 1: 30})

    def test_the_last_packet_of_a_side_has_an_element_around_it(self):
        """ffmpeg writes it so, to say how much of it is to be left out. The size of a cluster is
        not known in a file that cannot be written anew at an earlier place."""
        self.assertEqual(self.read(
            head() + b"\x1f\x43\xb6\x75" + GROWS + element(listening.TIMESTAMP, b"\0")
            + element(listening.BLOCK_GROUP, element(listening.BLOCK, packet(1, 0, bytes(70)))
                      + element(0x75A2, b"\x01\x02\x03")) + cluster(1, 500, 0)), {0: 70, 1: 500})

    @unittest.skipUnless(recorders.TOOLS, "needs ffmpeg and ffprobe")
    def test_each_second_is_counted_as_ffprobe_lists_its_packets(self):
        for far, near, titles in ((True, False, ("far", "near")), (False, True, ("near", "far"))):
            with self.subTest(titles):
                path = os.path.join(self.enterContext(recorders.tempfile.TemporaryDirectory()),
                                    ring.segment_name("a", T0))
                recorders.sound(path, far, near, seconds=8, titles=titles)
                listed = json.loads(subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "packet=stream_index,pts_time,size",
                     "-of", "json", path], capture_output=True, check=True,
                    timeout=60).stdout)["packets"]
                # ffprobe counts from where the sound begins, a few milliseconds into the file.
                first = min(float(one["pts_time"]) for one in listed)
                took = collections.Counter()
                for one in listed:
                    if one["stream_index"] == titles.index("far"):
                        second = int(float(one["pts_time"]) - first + 0.0005)
                        took[T0 + second] += int(one["size"])
                heard, file = collections.Counter(), listening.SoundFile(path)
                for second, count in file.more():
                    heard[second] += count
                file.close()
                self.assertEqual(heard, took)
                self.assertGreater(min(heard[T0 + n] for n in range(8)), listening.LOUD_BYTES)


@unittest.skipUnless(recorders.TOOLS, "needs ffmpeg and ffprobe")
class TheEncoder(recorders.Case):
    """What silence costs with the encoder of the recorder, on the ffmpeg of this computer."""

    def heard(self, *sounds):
        """What is heard in a file of these sounds, one after the other, on both sides."""
        path = os.path.join(self.root, ring.segment_name("a", T0))
        command = self.new_ring().writers[1].audio_command(path)
        joined = "".join(f"{sound}[{n}];" for n, sound in enumerate(sounds))
        joined += "".join(f"[{n}]" for n in range(len(sounds)))
        subprocess.run([self.cfg["ffmpeg"], "-v", "error", "-nostdin", "-filter_complex",
                        f"{joined}concat=n={len(sounds)}:v=0:a=1,asplit[far][near]",
                        "-map", "[far]", "-map", "[near]", *command[command.index("-c:a"):]],
                       check=True, capture_output=True, timeout=60)
        heard = listening.Listening(300)
        heard.hear([path])
        return heard

    NOISE = "anoisesrc=color=white:amplitude=0.3:sample_rate=48000:seed=1:duration=2"
    SILENCE = "anullsrc=r=48000:cl=mono:duration=60"

    def test_silence_after_a_sound_costs_as_much_as_sound_and_is_known_as_quiet(self):
        heard = self.heard(self.NOISE, self.SILENCE)
        since = heard.report(T0 + 62)["quiet_since"] - T0
        self.assertIn(since, range(2, 10), "the encoder needs a moment to come to one size")
        self.assertGreater(min(heard.taken[T0 + second][0] for second in range(since, 60)),
                           meetings.FACTOR * SILENCE, "a period of it has sound for the server")
        self.assertTrue(heard.close_now(T0 + 62))

    def test_silence_costs_next_to_nothing_with_a_new_encoder(self):
        heard = self.heard(self.SILENCE)
        self.assertLess(max(took for took, _least, _most in heard.taken.values()), 1.2 * SILENCE)
        self.assertEqual((heard.report(T0 + 60), heard.close_now(T0 + 60)),
                         ({"quiet_since": T0}, False))


class WhatTheRecorderDoes(recorders.Case):
    """The recorder's part in it, with a stand-in for the programs."""

    launcher = recorders.CaptureSeam.launcher

    def setUp(self):
        super().setUp()
        children = self.launcher()
        self.launched = lambda: [child.args[0] for child in children].count("ffmpeg")
        self.made = self.capturing_ring()
        self.made.capture.lasting = ("audio",)
        self.t = T0 + 100.0
        self.enterContext(mock.patch.object(S, "now", side_effect=lambda: self.t))
        self.asked = []
        self.made.wake = lambda: self.asked.append(self.finished())

    def finished(self):
        """The files of the sound that the uploader takes for finished, as it reads the status."""
        found = ring.closed(ring.list_segments(self.root), self.t,
                            writing=uploader.being_written(Path(self.root)))
        return [segment.start - T0 for segment in found if segment.track == "a"]

    def one_pass(self, sig="screen 1"):
        """What a pass of the recorder does after it has asked for the signal, without its wait."""
        listing = self.made.listing()
        if sig:
            self.made.listen(listing)
        status = self.made.status(self.made.turns(sig, listing), listing)
        self.made.write_status(status)
        self.made.ask(status)
        recorders.all_written(self.made)
        return status

    def begins(self, start):
        """The encoder of the sound begins the file of this second."""
        recorders.put(self.root, "a", T0 + start, size=start, mtime=self.t)

    def opens(self):
        """The files of the sound that the recorder opens from now on."""
        opened = []

        def opens(*given, **how):
            self.assertIs(how["opener"], files.removable, "or Windows lets nobody remove it")
            opened.append(open(*given, **how))
            return opened[-1]
        self.enterContext(mock.patch.object(listening, "open", opens, create=True))
        return opened

    def test_each_file_is_opened_once(self):
        """While other programs take every processor of a Windows computer, that can take many
        seconds with a file that is being written."""
        opened = self.opens()
        self.one_pass()
        for start in (100, 150):
            name = Path(self.root, ring.segment_name("a", T0 + start))
            for more in (head(), *(cluster(n, TALK, TALK) for n in range(3))):
                with open(name, "ab") as out:
                    out.write(more)
                self.t += 5
                self.one_pass()
        self.assertEqual([(os.path.basename(file.name), file.closed) for file in opened],
                         [(ring.segment_name("a", T0 + 100), True),
                          (ring.segment_name("a", T0 + 150), False)])
        self.assertEqual(sorted(self.made.listening.taken), [
            *range(T0 + 100, T0 + 103), *range(T0 + 150, T0 + 153)], "and read as it grows")

    def test_it_is_closed_before_the_status_says_that_nothing_is_recorded(self):
        """A deletion waits for that word. A removed file takes its room until it is closed."""
        opened, closed, write = self.opens(), [], self.made.write_status
        self.made.write_status = lambda status: (
            closed.append([file.closed for file in opened]), write(status))
        self.one_pass()
        Path(self.root, ring.segment_name("a", T0 + 100)).write_bytes(head())
        self.one_pass()
        self.one_pass(sig="")
        self.one_pass()
        self.assertEqual(closed, [[], [False], [True], [True, False]])

    def test_a_quiet_far_side_gives_the_sound_alone_a_new_file(self):
        self.one_pass()
        self.begins(100)
        video, audio = self.made.writers
        picture, encoder, feeder = video.proc, audio.proc, audio.feeder
        heard = []
        self.made.listening = SimpleNamespace(
            hear=lambda paths: heard.append([os.path.basename(path) for path in paths]),
            close_now=lambda t: t == T0 + 150, report=lambda t: {}, ended="", file=None,
            close=lambda: None)
        self.t += 45
        self.one_pass()
        self.assertIs(audio.proc, encoder)
        self.t += 5
        self.one_pass()
        self.assertEqual(heard, [[ring.segment_name("a", T0 + 100)]] * 2)
        self.assertIsNot(audio.proc, encoder)
        self.assertIs(audio.feeder, feeder)
        self.assertIs(video.proc, picture)
        self.assertIn("audio: a new file, because the far side is quiet", self.log_text())

    def test_the_upload_loop_is_asked_once_the_next_file_is_there_and_named(self):
        self.one_pass()
        self.begins(100)
        self.one_pass()
        self.assertEqual((self.asked, self.finished()), ([], []))
        self.made.writers[1].cut = True
        self.t += 50
        self.one_pass()         # the next encoder has begun no file so far
        self.assertEqual((self.asked, self.finished()), ([], []))
        self.begins(150)
        self.assertEqual(self.finished(), [], "the status does not name it yet")
        self.one_pass()
        self.assertEqual(self.asked, [[100]])
        self.one_pass()
        self.assertEqual(len(self.asked), 1)
        # At the end of a period ffmpeg begins the next file by itself.
        self.t = T0 + 301.0
        self.begins(300)
        self.one_pass()
        self.assertEqual(self.asked, [[100], [100, 150]])

    def test_a_file_that_the_status_names_too_early_is_waited_for(self):
        """A writer that does not last names its file itself, before its encoder has begun it."""
        self.made.capture.lasting = ()
        self.one_pass()
        self.begins(100)
        self.one_pass()
        self.t = T0 + 300.0
        self.assertEqual(self.one_pass()["writing"]["a"], ring.segment_name("a", T0 + 300))
        self.assertEqual(self.asked, [])
        self.begins(300)
        self.one_pass()
        self.assertEqual(self.asked, [[100]])

    def test_a_recorder_that_runs_by_itself_asks_nobody(self):
        del self.made.wake
        self.made = self.capturing_ring(root=os.path.join(self.tmp, "another"))
        self.made.wake()

    def test_a_pass_comes_early_while_a_file_of_the_sound_is_awaited(self):
        def rests(begins_at=None):
            """How many quarters of a second the recorder waits, where the file comes in one."""
            waits = []

            def sleep(seconds):
                waits.append(seconds)
                if len(waits) == begins_at:
                    self.begins(int(self.t) - T0)

            with mock.patch.object(S, "time", SimpleNamespace(sleep=sleep)):
                self.made.rest(S.PASS_SECONDS)
            self.assertEqual(set(waits), {0.25})
            return len(waits)

        self.assertEqual(rests(), 20, "nothing records")
        self.one_pass()
        self.assertEqual(rests(), 20, "it is still awaited")
        self.assertEqual(rests(begins_at=3), 3)
        self.one_pass()
        self.assertEqual(rests(), 20)
        self.t += 50
        self.made.writers[1].cut = True
        self.one_pass()
        self.assertEqual(rests(begins_at=2), 2)

    def test_a_pass_comes_as_soon_as_the_person_pauses_what_is_recorded(self):
        flag = Path(self.cfg["pause_path"])

        def rests(made, pauses_at=None):
            """How many quarters of a second the recorder waits, where the pause comes in one."""
            waits = []

            def sleep(seconds):
                waits.append(seconds)
                if len(waits) == pauses_at:
                    flag.touch()

            with mock.patch.object(S, "time", SimpleNamespace(sleep=sleep)):
                made.rest(S.PASS_SECONDS)
            return len(waits)

        self.one_pass()
        self.assertEqual(rests(self.made), 20)
        self.assertEqual(rests(self.made, pauses_at=3), 3)
        self.one_pass(sig="")
        self.assertEqual(rests(self.made), 20, "the pause is in force by now")
        flag.unlink()
        without = self.new_ring(root=os.path.join(self.tmp, "another"), capture="none")
        self.assertIsNone(without.capture)
        without.signal_text = ":7"
        self.assertEqual(rests(without, pauses_at=5), 5, "also where no module records")

    def rests_while(self, program=None):
        """How many quarters of a second the recorder waits. This program ends in the third."""
        waits = []

        def sleep(seconds):
            self.t += seconds
            waits.append(seconds)
            if program and len(waits) == 3:
                program.poll.return_value = 0

        with mock.patch.object(S, "time", SimpleNamespace(**{**vars(time), "sleep": sleep})):
            self.made.rest(S.PASS_SECONDS)
        return len(waits)

    def test_a_pass_comes_as_soon_as_a_writer_has_ended(self):
        """A sound server can let go of a stream after hours, and ffmpeg ends then as at the end of
        a file. A writer that was started just now waits for its next pass. Where its programs
        cannot run, they would be started four times a second."""
        video, audio = self.made.writers
        self.one_pass()
        for writer, program in ((audio, "proc"), (audio, "feeder"), (video, "proc"),
                                (video, "feeder")):
            with self.subTest(writer=writer.name, program=program):
                self.assertEqual(self.rests_while(), 20)
                before = writer.restarts
                self.assertEqual(self.rests_while(getattr(writer, program)), 3)
                self.one_pass()
                self.assertEqual(writer.restarts, before + 1)
                self.assertEqual(self.rests_while(getattr(writer, program)), 20)
                self.one_pass()

    def test_it_comes_once_for_a_writer_that_is_not_started_again(self):
        audio = self.made.writers[1]
        self.one_pass()
        self.rests_while()
        audio.proc.poll.return_value = 0    # after its turn, and before the recorder waits
        audio.next_start_at = self.t + 60
        self.assertEqual(self.rests_while(), 0)
        self.one_pass()
        self.assertEqual((audio.proc, self.rests_while()), (None, 20))

    def test_a_writer_that_ends_while_nothing_is_to_be_recorded_brings_no_pass(self):
        """A pass without a signal starts nothing and leaves it as it is, so there is no hurry."""
        audio = self.made.writers[1]
        self.one_pass()
        self.rests_while()
        audio.proc.poll.return_value = 0
        self.one_pass(sig="")
        self.assertIsNotNone(audio.proc)
        self.assertEqual(self.rests_while(), 20)

    def test_a_module_is_asked_for_a_change_only_while_the_passes_ask_it(self):
        """While the recorder waits for its ring they do not, and nothing would take note of the
        change. One pass would follow the other without a rest, until the ring is there."""
        waits = []

        def rests():
            """How many quarters of a second the recorder waits."""
            waits.clear()
            with mock.patch.object(S, "time", SimpleNamespace(sleep=waits.append)):
                self.made.rest(S.PASS_SECONDS)
            return len(waits)

        self.one_pass()
        self.assertEqual(rests(), 20, "a module need not know of any")
        self.made.capture.changed = lambda: len(waits) >= 3
        self.assertEqual(rests(), 3)
        with mock.patch.object(self.made, "away", return_value=True):
            self.assertEqual(rests(), 20)

    def test_the_status_says_since_when_the_far_side_is_quiet_while_the_sound_is_recorded(self):
        self.made.listening.report = lambda t: {"quiet_since": T0 + 50}
        self.assertEqual(self.one_pass()["audio"]["quiet_since"], T0 + 50)
        self.assertNotIn("quiet_since", self.one_pass(sig="")["audio"])

    def loses_a_side(self, start, begins=True):
        """The writer of the sound, whose near side has got nothing for six seconds in the file of
        this second. With `begins` a new ffmpeg has both sides and begins its file."""
        audio = self.made.writers[1]
        self.one_pass()
        name = Path(self.root, ring.segment_name("a", T0 + start))
        name.write_bytes(head() + b"".join(cluster(n, TALK, TALK if n < 20 else None)
                                           for n in range(26)))
        audio.await_file = lambda: self.begins(int(self.t) - T0) if begins else None
        self.t = T0 + start + 26.0
        return audio

    def anew(self, audio, passes, seconds=5):
        """At which of so many passes the writer has another ffmpeg than before, by the seconds from
        now on."""
        found, now, encoder = [], self.t, audio.proc
        for _ in range(passes):
            self.one_pass()
            if audio.proc is not encoder:
                found.append(self.t - now)
                encoder = audio.proc
            self.t += seconds
        return found

    def test_a_side_that_has_ended_is_read_anew(self):
        """The ffmpeg of a writer that lasts would write on without it for days. The present one
        ends once the next one has its file, and the log says it once."""
        audio = self.loses_a_side(100)
        before = audio.proc
        self.assertEqual(self.anew(audio, 6), [0])
        self.assertIsNotNone(before.poll())
        self.assertIsNone(audio.proc.poll())
        self.assertEqual(self.log_text().count(
            "audio: one side has ended and the other goes on; a new ffmpeg takes over once it has "
            "both"), 1)
        self.assertNotIn("a new file with new programs", self.log_text())

    def test_new_programs_that_were_started_meanwhile_have_both_sides_already(self):
        """Their file can take a while to come, and until then the newest one is that of the ones
        before, also where a writer has new programs for each file."""
        for lasting in (("audio",), ()):
            with self.subTest(lasting=lasting):
                self.made.capture.lasting = lasting
                self.t = T0 + 100.0
                audio = self.loses_a_side(100, begins=False)
                audio.renew = True      # another device
                self.assertEqual(self.anew(audio, 4), [0])
                self.assertFalse(audio.tries)
                self.doCleanups()
                self.setUp()

    def test_a_side_that_the_programs_before_had_lost_brings_no_others(self):
        """Their file is the newest until that of the new ones is there. The ffmpeg before can write
        in it meanwhile, where it could not be ended in time."""
        for goes_on in (False, True):
            with self.subTest(goes_on=goes_on):
                self.t = T0 + 100.0
                audio = self.made.writers[1]
                self.one_pass()
                before = mock.Mock(poll=mock.Mock(return_value=None)), audio.encoders[0][1]
                name = Path(self.root, ring.segment_name("a", T0 + 100))
                name.write_bytes(head() + b"".join(cluster(n, TALK, TALK) for n in range(20)))
                audio.await_file = lambda: None
                self.t = T0 + 120.0
                audio.renew = True
                self.assertEqual(self.anew(audio, 1), [0])
                if goes_on:
                    audio.encoders.insert(0, before)
                with open(name, "ab") as out:
                    out.write(b"".join(cluster(n, TALK, None) for n in range(20, 26)))
                started = self.launched()
                self.assertEqual(self.anew(audio, 3), [])
                self.assertEqual(self.launched(), started, "one that is tried and ended again")
                self.doCleanups()
                self.setUp()

    def test_a_writer_that_has_ended_is_started_and_nothing_is_tried(self):
        self.made.capture.lasting = ()
        audio = self.loses_a_side(100, begins=False)
        audio.proc.poll.return_value = 0
        started = self.launched()
        self.assertEqual(self.anew(audio, 1), [0])
        self.assertEqual((self.launched() - started, audio.tries), (1, False))

    def test_the_present_one_goes_on_where_the_next_one_gets_nothing_of_a_side(self):
        """ffmpeg begins no file before it has something of each side. A source can be there and
        give nothing, and the other side would be in no file until it does. Another one is tried
        once in a minute, and takes over when the source is back."""
        audio = self.loses_a_side(100, begins=False)
        encoder, started = audio.proc, self.launched()
        self.assertEqual(self.anew(audio, 13), [])
        self.assertIsNone(encoder.poll())
        self.assertEqual(self.launched() - started, 2, "at once and a minute later")
        self.assertEqual([one.poll() is None for one, _name in audio.encoders], [True])
        self.assertEqual(self.log_text().count("one side has ended"), 1)
        audio.await_file = lambda: self.begins(int(self.t) - T0)
        self.t += 55
        self.assertEqual(self.anew(audio, 1), [0])
        self.assertIsNotNone(encoder.poll())

    def test_it_is_not_tried_right_before_a_change_of_files(self):
        """Two that cut their files themselves could begin one in the same second there."""
        audio = self.loses_a_side(263)
        self.assertEqual(self.t - T0, 289)
        self.assertEqual(self.anew(audio, 2), [])
        self.begins(300)
        self.assertEqual(self.anew(audio, 1), [])

    def test_a_file_from_before_the_clock_was_set_back_is_not_the_open_one(self):
        """Its name is later than that of the file that follows. The uploader would take that one
        for finished while it is written."""
        recorders.put(self.root, "a", T0 + 3700, mtime=T0 + 3800)
        audio = self.made.writers[1]
        self.assertIsNone(self.one_pass()["writing"]["a"])
        self.assertFalse(audio.begun())
        self.begins(100)
        self.t += 5
        self.assertEqual(self.one_pass()["writing"]["a"], ring.segment_name("a", T0 + 100))
        self.assertTrue(audio.begun())
        self.assertNotIn(100, self.finished())

    def test_a_name_to_which_the_clock_comes_again_is_that_of_the_open_file(self):
        """The files are cut at the full five minutes, so ffmpeg writes the new one in the place of
        the old one."""
        recorders.put(self.root, "a", T0 + 300, mtime=T0 + 400)
        self.one_pass()
        self.begins(100)
        self.t = T0 + 290.0
        self.assertEqual(self.one_pass()["writing"]["a"], ring.segment_name("a", T0 + 100))
        self.t = T0 + 305.0
        self.begins(300)
        for _ in range(2):
            self.assertEqual(self.one_pass()["writing"]["a"], ring.segment_name("a", T0 + 300))
            heard = self.made.listening
            self.assertEqual(heard.file.name, ring.segment_name("a", T0 + 300))
            self.t += 5
        self.one_pass()
        self.assertIs(self.made.listening, heard, "what was heard of it is kept")

    def test_nor_do_such_files_hide_that_the_open_one_grows(self):
        """The two that were written last are counted for it. The writer would begin anew every few
        minutes for as long as the clock takes to come to that time again."""
        for start in (3700, 4000):
            recorders.put(self.root, "a", T0 + start, mtime=T0 + start + 100)
        audio = self.made.writers[1]
        self.one_pass()
        self.begins(100)
        name, encoder = Path(self.root, ring.segment_name("a", T0 + 100)), audio.proc
        for _ in range(int(self.made.cfg["stall_seconds"]) // 5 + 4):
            with open(name, "ab") as out:
                out.write(b"more")
            os.utime(name, (self.t, self.t))
            self.t += 5
            self.one_pass()
        self.assertIs(audio.proc, encoder)
        self.assertNotIn("audio: no output", self.log_text())

    def test_the_sound_is_listened_to_after_the_clock_was_set_back(self):
        """What was heard has seconds that lie ahead then, and the present ones would count for
        nothing until the clock has come to them."""
        audio = self.made.writers[1]
        self.t = T0 + 3700.0
        self.one_pass()
        Path(self.root, ring.segment_name("a", T0 + 3700)).write_bytes(
            head() + b"".join(cluster(n, TALK, TALK) for n in range(20)))
        self.t += 20
        self.one_pass()
        self.assertGreater(self.made.listening.end, T0 + 3700)
        self.t = T0 + 100.0
        audio.proc.poll.return_value = 0        # the filters have ended it
        self.one_pass()
        Path(self.root, ring.segment_name("a", T0 + 100)).write_bytes(
            head() + b"".join(cluster(n, TALK, TALK) for n in range(20)))
        self.t += 20
        self.one_pass()
        self.assertEqual(self.made.listening.file.name, ring.segment_name("a", T0 + 100))
        self.assertTrue(T0 + 100 < self.made.listening.end <= self.t)

    def test_a_pause_and_a_lock_close_the_files_as_before(self):
        self.one_pass()
        self.begins(100)
        self.made.listening.close_now = lambda t: self.fail("a file is to be closed early")
        with mock.patch.object(self.made.capture, "signal", return_value=""):
            self.assertEqual(self.one_pass(sig="")["audio"]["state"], "no_signal")
        self.assertFalse(self.made.writers[1].cut)
        self.assertEqual(self.asked, [])

    def test_the_writer_that_has_ended_is_asked_for_nothing(self):
        self.one_pass()
        self.made.writers[1].stop()
        self.made.listening.close_now = lambda t: self.fail("it has no file to close")
        self.made.listen(self.made.listing())


@played.needs_ffmpeg
class WhatTheServerPlays(played.PlayCase):
    def test_a_period_with_four_files_of_the_sound_plays_as_one(self):
        self.picture(T0, seconds=12, ended=T0 + 12)
        for start in (0, 3, 6, 9):
            self.sound(T0 + start, far=(0, 3), seconds=3, ended=T0 + start + 3)
        self.assertNear(played.heard(self.play(T0).path), [(0.0, 12.0)])


class WhatTheServerMakesOfShorterFiles(unittest.TestCase):
    def test_a_deletion_takes_the_file_that_holds_the_stretch_alone(self):
        files = [(T0, T0 + 145), (T0 + 145, T0 + 210), (T0 + 210, T0 + 300)]
        for (first, last), gone in (((150, 160), [1]), ((140, 150), [0, 1]), ((250, 260), [2])):
            with self.subTest(first=first):
                self.assertEqual([number for number, (start, ended) in enumerate(files)
                                  if ring.may_hold(start, ended, T0 + first, T0 + last)], gone)

    def test_the_search_finds_the_same_meeting(self):
        """The last period of a call, whose sound is closed twice after its end, and one in which
        the others were silent for a while."""
        whole = measured.quiet_hours(loud=(8, 9, 10, 11))
        shorter = []
        for row in whole:
            period = (row["start"] - T0) // 300
            if period not in (9, 11):
                shorter.append(row)
                continue
            # A quarter of the period is silence, in two of the three files.
            for begins, seconds in ((0, 200.0), (200, 60.0), (260, 40.0)):
                silence = measured.QUIET * (seconds if begins else 25) / 300
                loud = row["far"] - measured.QUIET * 125 / 300 if begins == 0 else 0
                shorter.append({**row, "name": ring.segment_name("a", row["start"] + begins),
                                "start": row["start"] + begins, "seconds": seconds,
                                "far": int(silence + loud)})
        now = T0 + 24 * 300
        spans = [[(one["start"], one["end"]) for one in meetings.found(rows, now)[0]]
                 for rows in (whole, shorter)]
        self.assertEqual(len(spans[0]), 1)
        self.assertEqual(spans[0], spans[1])


CALL = f"""
import array, math, sys, time
rate, done, phase, start = 48000, 0, 0.0, time.monotonic()
while True:
    due = int((time.monotonic() - start) * rate) - done
    if due <= 0:
        time.sleep(0.01)
        continue
    block = array.array("h", bytes(4 * due))
    for n in range(due):
        pitch = {recorders.TONE_FROM} + {recorders.TONE_RISES} * (done + n) / rate
        phase += 2 * math.pi * pitch / rate
        tone = int(12000 * math.sin(phase))
        block[2 * n] = tone if done + n < 4 * rate else 0
        block[2 * n + 1] = tone
    sys.stdout.buffer.write(block.tobytes())
    sys.stdout.buffer.flush()
    done += due
"""
"""A feeder of the sound: a rising tone on the near side, and on the far side for four seconds."""


@unittest.skipUnless(recorders.TOOLS and os.name == "posix", "needs ffmpeg, ffprobe and POSIX")
class ARecorderHearsTheEndOfACall(unittest.TestCase):
    def test_both_files_are_sent_whole_and_the_sound_goes_on_in_the_next_one(self):
        """The recorder with its passes, a real ffmpeg and a feeder that lasts, in short: a quiet
        of three seconds after two of talk, and four more to the second close."""
        for name, value in (("QUIET_SECONDS", 3), ("CHIME_SECONDS", 0), ("TALK_SECONDS", 2),
                            ("AGAIN_SECONDS", 4), ("EDGE_SECONDS", 1)):
            self.enterContext(mock.patch.object(listening, name, value))
        self.enterContext(mock.patch.object(S, "PASS_SECONDS", 1))
        made = recorders.RealWriters.lasting_sound(self, CALL)
        # Its passes would remove files from a disk with less room than the recorder keeps free.
        made.cfg.update(segment_seconds=86400, bound_path=None, min_free_bytes=0)
        made.listening.period = 86400
        made.capture.signal = lambda desktop_signal: "screen 1"
        root, sent = Path(made.cfg["root"]), []

        def wake():
            found = ring.closed(ring.list_segments(root), time.time(),
                                writing=uploader.being_written(root))
            sent.append([segment.name for segment in found if segment.track == ring.AUDIO])
            made.stop_flag = len(sent) == 2

        made.wake = wake
        patience = threading.Timer(90, made.signal)
        patience.start()
        self.addCleanup(patience.cancel)
        before = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}
        feeders = []
        turns = made.turns
        made.turns = lambda *given: (turns(*given), feeders.append(made.writers[1].feeder.pid))[0]
        try:
            with recorders.patient():
                made.run()
        finally:
            for number, handler in before.items():
                signal.signal(number, handler)

        files = [segment.name for segment in ring.list_segments(root)
                 if segment.track == ring.AUDIO]
        self.assertEqual(len(files), 3, files)
        self.assertEqual(sent, [files[:1], files[:2]])
        self.assertIsNone(made.listening.file.held, "a recorder that has ended has none open")
        self.assertEqual(len(set(feeders)), 1, "one feeder for all of them")

        def side(name, number):
            heard = subprocess.run(
                ["ffmpeg", "-v", "error", "-nostdin", "-i", str(root / name), "-map",
                 f"0:a:{number}", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
                capture_output=True, check=True, timeout=60).stdout
            return array.array("h", heard)

        self.assertGreater(max(side(files[0], 0)), 6000)
        self.assertLess(max(side(files[1], 0)), 100, "the far side is quiet, and still the far one")
        old, new = (side(name, 1) for name in files[:2])
        ends = len(old) / 48000 + recorders.tone_at(old, len(old) - 14400, len(old))
        missing = recorders.tone_at(new, 2400, 16800) - ends
        self.assertGreater(missing, -0.03)
        self.assertLess(missing, 1, "seconds of the sound that are in neither file")


if __name__ == "__main__":
    unittest.main()
