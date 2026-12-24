"""The recorder: writes the screen and the sound of this computer into a ring.

`supervisor` is the part that is the same on every system. It keeps one writer per track
running, cuts the segments, prunes the ring to its size limit and writes `status.json`. A writer
is an `ffmpeg` process, on some systems fed by a second process.

What differs per system is where pictures and samples come from and when recording is allowed.
That is a capture module, chosen by `sys.platform`:

    linux     X11 through ffmpeg; Wayland through the ScreenCast portal
    macos     ScreenCaptureKit, through the helper application
    windows   Desktop Duplication through ffmpeg; WASAPI for sound

`shared` holds what the macOS and Windows modules have in common.

A capture module provides one class, `Capture(cfg, writers, die_with_parent)`. The supervisor
asks it for the arguments and feeders of each writer, tells it when a feeder ends, and asks it
on every pass whether recording is allowed now: the person is logged in at the screen, the
screen is not locked, recording is not paused and this computer is paired with a server.
"""
