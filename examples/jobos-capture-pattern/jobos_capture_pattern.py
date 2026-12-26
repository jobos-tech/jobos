"""An example of a capture module for JobOS that comes as a package of its own.

It records no screen and no microphone. The picture is ffmpeg's test picture, which has the time
since the start of its file written into it, and the sound is a tone on the far side and silence
on the near one. So it shows everything that a real module has, and it records on a computer
that has neither a desktop nor a sound device. `pyproject.toml` beside this file names the
class below in the entry-point group `jobos.capture` under the word `pattern`, and JobOS uses it
where the recorder's settings say

    {"capture": "pattern", "pattern": {"size": "640x360"}}

JobOS imports this module only then. The second key is this module's own and can be left out.

The ring, its limits, the restarts and the delivery are the recorder's. A capture module says
when recording is allowed and where the picture and the sound come from. This one has ffmpeg
make both, so it needs no program of its own that feeds ffmpeg.
"""

import re
import subprocess

from jobos.client.recorder import shared

SIZE = "1280x720"

TONE = ["-re", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000"]
SILENCE = ["-re", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"]
# `-re` holds each source to the speed of the clock. Without it ffmpeg makes hours of picture
# and sound in a minute, and a file would hold more time than it stands for.


def size_in(cfg):
    """The size of the picture in the recorder's settings, as ffmpeg takes it. The recorder
    leaves the keys that it does not know to the module."""
    options = cfg.get("pattern", {})
    size = options.get("size", SIZE) if isinstance(options, dict) else None
    # The color of four pixels, two by two, is encoded as one.
    if not re.fullmatch("[1-9][0-9]{0,2}[02468]x[1-9][0-9]{0,2}[02468]", str(size)):
        raise ValueError(f"the setting `pattern.size` is {size!r}, and a picture needs two even "
                         f"numbers such as {SIZE}")
    return size


class Pattern(shared.Capture):
    """The module. What it does not say here, the base class says."""

    kind = "pattern"
    """What the status calls the session that is recorded."""

    profile = "pattern"
    """The kind of source, which the status names as well. A module for a screen leaves it as
    it is in the base class: `desktop`."""

    audio_maps = ("0:a", "1:a")
    """The far and the near side: the sound of the first and of the second input below."""

    def __init__(self, cfg, writers, die_with_parent):
        super().__init__(cfg, writers, die_with_parent)
        # What is wrong here keeps the recorder from starting, and the person reads why.
        self.size = size_in(cfg)

    def login(self):
        """The gate of the base class records while somebody is logged in and the screen is
        not locked. A test picture is there without anybody, and nothing covers it. The gate
        itself still waits for the pairing and for the end of a pause."""
        return True, False

    def screen(self):
        return f"test picture {self.size}"

    def report(self, segments):
        """What `login` answers is for the gate. Whoever reads the status is told that this is
        no login at a computer's screen."""
        return dict(super().report(segments), seat=False)

    def feeder_command(self, writer):
        """Neither writer has one: ffmpeg makes the picture and the sound itself."""
        return None

    def video_arguments(self):
        rate = self.cfg["fps"]
        # A key frame this often lets a player and the server find a moment quickly.
        gop = str(int(self.cfg["gop_seconds"] * rate))
        return "libx264", [
            "-re", "-f", "lavfi", "-i", f"testsrc2=size={self.size}:rate={rate}",
            "-c:v", "libx264", "-preset", self.cfg["video_preset"],
            "-crf", str(self.cfg["video_crf"]), "-g", gop, "-keyint_min", gop,
            "-pix_fmt", "yuv420p"]

    def audio_inputs(self):
        return TONE + SILENCE

    @classmethod
    def needs(cls, cfg):
        """What `jobos client check` says of this module, beside the ffmpeg that it looks for
        itself. The answer comes from ffmpeg: it makes and encodes a tenth of a second.
        An error that is raised here is said by JobOS as a need that is not met."""
        done = subprocess.run(
            [cfg["ffmpeg"], "-hide_banner", "-loglevel", "error", "-nostdin", "-t", "0.1",
             "-f", "lavfi", "-i", f"testsrc2=size={size_in(cfg)}", "-t", "0.1", *TONE,
             "-c:v", "libx264", "-c:a", "libopus", "-f", "null", "-"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        said = done.stderr.strip().splitlines()
        return [("ffmpeg's test sources, libx264 and libopus", done.returncode == 0,
                 said[0] if said else "")]
