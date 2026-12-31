"""How many pictures a second the recorder takes on Linux, by itself and as a person sets it."""

import json
import os
import re
import unittest
from pathlib import Path

from jobos.client.recorder import supervisor as S
from tests import test_recorder_linux as their
from tests import test_recorder_supervisor as shared


@their.linux_only
class PicturesASecond(shared.Case):
    def rates(self, **settings):
        """The pictures a second in each place that is told a number of them, and the
        pictures from one key frame to the next, with these settings in the settings file:
        of the grab on X11, by the supervisor and by the feeder, and on Wayland of what encodes the
        picture and of the writer, which dates the pictures by counting them."""
        path = os.path.join(self.tmp, "recorder.json")
        with open(path, "w", encoding="utf-8") as out:
            json.dump(settings, out)
        cfg = dict(self.cfg, fps=S.load_config(path)["fps"])

        def after(command, word):
            return command[command.index(word) + 1]

        grab = S.Writer("video", "v", cfg, None).video_command("v.mkv")
        capture, _ = their.recorder_of(their.settings(
            Path(self.tmp), fps=cfg["fps"], gop_seconds=cfg["gop_seconds"]))
        capture.session = ("5", "x11")
        fed = capture.feeder_command()[-1]
        capture.session = ("5", "wayland")
        asked = capture.feeder_command()
        pipeline = " ".join(their.linux.pipeline(
            3, their.linux.Stream(5), *asked[asked.index("feed") + 2:]))
        [encoded] = re.findall(r"framerate=(\d+)/1 ", pipeline)
        [apart] = re.findall(r"key-int-max=(\d+) ", pipeline)
        return {"grab": (after(grab, "-framerate"), after(grab, "-g")), "fed": fed,
                "encoded": (encoded, apart),
                "dated": after(capture.video_arguments()[1], "-framerate")}

    def test_ten_are_taken_and_a_key_frame_comes_every_five_seconds(self):
        self.assertEqual(self.rates(), {"grab": ("10", "50"), "fed": "10",
                                        "encoded": ("10", "50"), "dated": "10"})

    def test_a_persons_own_number_is_taken(self):
        self.assertEqual(self.rates(fps=30), {"grab": ("30", "150"), "fed": "30",
                                              "encoded": ("30", "150"), "dated": "30"})


if __name__ == "__main__":
    unittest.main()
