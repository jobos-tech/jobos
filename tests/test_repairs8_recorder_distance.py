"""How far apart the key frames of a recording are, by itself and as a person sets it."""

import json
import os
import re
import unittest
from unittest import mock

from jobos import ring
from jobos.client.recorder import linux, macos, windows
from jobos.client.recorder import supervisor as S
from jobos.server import timeline
from tests import test_recorder_linux as stand_ins
from tests import test_recorder_supervisor as shared


class Apart(shared.Case):
    def settings(self, **own):
        """The recorder's settings with `own` in the settings file, as a recorder reads them."""
        path = os.path.join(self.tmp, "recorder.json")
        with open(path, "w", encoding="utf-8") as out:
            json.dump(own, out)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": self.home}):
            return dict(S.load_config(path), state_dir=self.cfg["state_dir"], display=":7",
                        holder_python="python")

    def seconds(self, cfg):
        """How far apart the key frames are to be in each place that tells an encoder: by the
        number of pictures from one to the next where they come at a fixed rate, and by the seconds
        of the stream where a feeder hands them over."""
        found = {}
        for encoder in ("libx264", "vaapi"):
            grab = S.Writer("video", "v", dict(cfg, video_encoder=encoder), None)
            words = grab.video_command("v.mkv")
            found[f"X11, {encoder}"] = int(words[words.index("-g") + 1]) / cfg["fps"]
        capture, [video, _] = stand_ins.recorder_of(cfg)
        capture.session = ("5", "x11")
        for encoder in ("libx264", "vaapi"):
            with mock.patch.object(video, "video_encoder", return_value=encoder):
                found[f"X11 through a feeder, {encoder}"] = self.forced(capture)
        capture.session = ("5", "wayland")
        asked = capture.feeder_command()
        pipeline = " ".join(linux.pipeline(3, linux.Stream(5), *asked[asked.index("feed") + 2:]))
        found["Wayland"] = int(re.search(r"key-int-max=(\d+) ", pipeline)[1]) / cfg["fps"]
        full_hd = windows.Monitor("", (0, 0, 1920, 1080), True, 0)
        for module, screen in ((macos, {"shape": (0, 1920, 1080)}),
                               (windows, {"screens": [full_hd], "tested": full_hd.size,
                                          "encoder": "libx264"})):
            # Without its start, which asks the system for the screen and more.
            capture = module.Capture.__new__(module.Capture)
            vars(capture).update(screen, cfg=cfg)
            found[module.__name__.rsplit(".", 1)[1]] = self.forced(capture)
        return found

    def forced(self, capture):
        """After how many seconds a key frame is forced."""
        words = capture.video_arguments()[1]
        forced = words[words.index("-force_key_frames") + 1]
        return float(re.fullmatch(r"expr:gte\(t,n_forced\*([\d.]+)\)", forced)[1])

    def test_every_encoder_makes_one_every_five_seconds(self):
        for system in ("linux", "darwin", "win32"):
            with mock.patch.object(S.sys, "platform", system):
                self.assertEqual(self.defaults()["gop_seconds"], 5, system)
        found = self.seconds(self.settings())
        self.assertEqual(found, {"X11, libx264": 5, "X11, vaapi": 5, "Wayland": 5,
                                 "X11 through a feeder, libx264": 5,
                                 "X11 through a feeder, vaapi": 5, "macos": 5, "windows": 5})

    def test_a_persons_own_number_is_taken_by_every_encoder(self):
        self.assertEqual(set(self.seconds(self.settings(gop_seconds=2)).values()), {2})

    def test_a_file_begins_in_time_to_continue_the_one_before_it(self):
        """Where ffmpeg cuts the files, one begins with the first key frame after the boundary
        of a period. The server takes it for the same recording while it begins no more than
        `LATE_SECONDS` after the boundary. A picture is on its way for up to a second."""
        self.assertLess(self.settings()["gop_seconds"] + 1, timeline.LATE_SECONDS)

    def test_a_writer_between_two_key_frames_is_not_taken_for_one_that_has_ended(self):
        cfg = self.settings()
        self.assertLess(2 * cfg["gop_seconds"], min(ring.QUIET, cfg["stall_seconds"]))


if __name__ == "__main__":
    unittest.main()
