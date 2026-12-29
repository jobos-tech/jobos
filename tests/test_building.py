"""One video file of a stretch of a recorded day.

A file is built from the pieces that the player plays, so the first thing held here is what the
player starts.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import play, timeline
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period


class Case(unittest.TestCase):
    """Records and an archive in a temporary place, with one paired computer."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "server.db")
        self.addCleanup(self.store.close)
        self.archive = Archive(self.root / "data")
        self.store.add_job("acme")
        self.one, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")

    def place(self, track, start, ended=None):
        """Where an archived segment lies, with its row in the records."""
        name = ring.segment_name(track, start)
        path = self.archive.path("acme", self.one.id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.store.record_segment(self.one.id, "acme", name, track, start, 100, "0" * 64, ended)
        return path

    def rows(self, track):
        return self.store.segments("acme", track=track)


PROBE = ("/programs/ffprobe -v error -show_entries stream=codec_type -of json "
         "-f matroska -protocol_whitelist file -i {}")
"""How the player asks for the streams of a sound file."""

MAKE = (
    "/programs/ffmpeg -v error -nostdin -y -f matroska -protocol_whitelist file -i VIDEO "
    "-f matroska -protocol_whitelist file -i SOUND-1 "
    "-f matroska -protocol_whitelist file -i SOUND+2 "
    "-f matroska -protocol_whitelist file -i SOUND+7 -filter_complex "
    "anullsrc=r=48000:cl=mono:d=600[silence];"
    "[1:a:0]aresample=48000,aformat=channel_layouts=mono,atrim=start_sample=48000[s1x0];"
    "[1:a:1]aresample=48000,aformat=channel_layouts=mono,atrim=start_sample=48000[s1x1];"
    "[2:a:0]aresample=48000,aformat=channel_layouts=mono,adelay=96000S:all=1[s2x0];"
    "[3:a:0]aresample=48000,aformat=channel_layouts=mono,adelay=336000S:all=1[s3x0];"
    "[3:a:1]aresample=48000,aformat=channel_layouts=mono,adelay=336000S:all=1[s3x1];"
    "[silence][s1x0][s1x1][s2x0][s3x0][s3x1]"
    "amix=inputs=6:duration=first:normalize=0:dropout_transition=0[sound] "
    "-map 0:v:0 -map [sound] -c:v copy -c:a aac -b:a 96k -ac 1 -shortest "
    "-map_metadata -1 -map_chapters -1 -movflags +faststart -f mp4 TARGET")
"""How it has a file made of a picture, a sound file that began a second before it, one with a
single stream two seconds after it, one that cannot be read, and one seven seconds after it."""


class Player(Case):
    """What `play` starts, and the part of it that a build uses too. Nothing is started here."""

    def test_what_the_player_starts_is_what_it_started_before(self):
        """The words of every program for one recording, against texts that were kept from before
        the building of a file took a function out of the making."""
        streams = {-1: 2, 2: 1, 4: 0, 7: 2}
        names = {str(self.place("v", T0)): "VIDEO"}
        for at in streams:
            names[str(self.place("a", T0 + at))] = f"SOUND{at:+d}"
        started = []

        def asked(command, **_):
            started.append([names.get(word, word) for word in command])
            count = streams[int(started[-1][-1].removeprefix("SOUND"))]
            return mock.Mock(returncode=0, stdout=json.dumps(
                {"streams": [{"codec_type": "audio"}] * count}))

        def run(command, gone=None):
            names[command[-1]] = "TARGET"
            started.append([names.get(word, word) for word in command])
            return 1        # as when ffmpeg made nothing

        with mock.patch.object(play, "_where", self.root / "work"), \
                mock.patch.object(play.subprocess, "run", asked), \
                mock.patch.object(play, "run", run), \
                mock.patch.object(play.programs, "find", lambda name: f"/programs/{name}"), \
                mock.patch.object(play.programs, "ffprobe_for",
                                  lambda ffmpeg: f"/programs/{ffmpeg}".replace("mpeg", "probe")), \
                self.assertRaises(timeline.TimelineError):
            play.recording(self.store, self.archive, "acme", T0 + 1)
        self.assertEqual([" ".join(words) for words in started],
                         [*(PROBE.format(f"SOUND{at:+d}") for at in streams), MAKE])
        # No word of the command has a space in it, so the text says where each one ends.
        self.assertEqual([word for words in started for word in words if " " in word], [])

    def test_the_sounds_are_laid_by_their_starts_and_one_without_streams_is_left_out(self):
        self.place("v", T0)
        paths = {at: self.place("a", T0 + at) for at in (-3, 0, 5)}
        counted = []

        def count(path):
            counted.append(path)
            return {-3: 2, 0: 0, 5: 1}[next(at for at in paths if paths[at] == path)]

        found = play.laid(self.archive, "acme", self.rows("v")[0], self.rows("a"), count)
        self.assertEqual(found, [(paths[-3], -3, 2), (paths[5], 5, 1)])
        self.assertEqual(counted, list(paths.values()), "each file is asked once, in its order")
        self.assertEqual(play.laid(self.archive, "acme", self.rows("v")[0], [], count), [])


if __name__ == "__main__":
    unittest.main()
