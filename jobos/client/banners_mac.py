"""The switch of macOS that holds back the banners of all programs while one records the screen.

macOS comes with it at Notifications Off, and JobOS records for as long as the computer is used. So
a person would see no banner of their mail, their chats and their calendar, and nothing would tell
them why.

JobOS cannot tell how the switch stands. macOS refuses its file, without a question, to every
program that has no Full Disk Access, and `defaults export` ends well for that file and says nothing
of the switch. So the setup says it to everybody once, and the status, which would have to say it
for ever, does not.
"""

from __future__ import annotations

from jobos import paths
from jobos.client import told

PAGE = "x-apple.systempreferences:com.apple.Notifications-Settings.extension"
"""What opens the page of System Settings that has the switch."""

HELD_BACK = ("While JobOS records, macOS shows no banners of your other programs, mail and chats "
             "among them, until you allow it once.")
WHERE = ("In System Settings, under Notifications, set \"when mirroring or sharing the display\" "
         "to Allow Notifications. It counts at once, and also in a call in which you show your "
         "screen.")


def at_the_setup(dirs: paths.Dirs, terminal, asks: bool) -> None:
    """Say it to a person who was not told yet, and where they change it. With `asks` they are asked
    whether the page opens now. `terminal` is the one of the setup."""
    from jobos.client.recorder import macos

    if not told.for_the_first_time(dirs, HELD_BACK):
        return
    terminal.say(HELD_BACK)
    if asks and terminal.choose("Open the page where you allow it?", ["Yes.", "Not now."]) == 0:
        macos.show_settings(PAGE)
    terminal.say(WHERE)
