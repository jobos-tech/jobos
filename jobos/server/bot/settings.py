"""The switches of a bot: one for each kind of message that a part of this server tells, and those
that the parts have themselves. They hold for everybody on the bot, and admins turn them.

A part can say something beside them and have buttons there (`Feature.beside`). One that fails with
that has nothing there, and takes no switch away from anybody."""

from __future__ import annotations

from jobos.server.bot.desk import KINDS, attempted
from jobos.server.bot.feature import (BUTTONS, MENU, MOST, Bold, Button, Feature, Press, Screen,
                                      in_rows, size)


class Settings(Feature):
    """A button for each switch. Its data has what the press makes of it, and not that it is to be
    turned: a press that comes late, or after somebody else's, does what the button said."""

    name = "settings"
    label = "Settings"
    least = "admin"

    def pressed(self, press: Press) -> Screen | str | None:
        whose, _, rest = press.data.partition(":")
        key, _, on = rest.rpartition(":")
        why = self._turned(press, whose, key, on == "on") if on in ("on", "off") else None
        screen = self._screen(press.job)
        if not why:
            return screen
        press.desk.show(press.who, screen, on=press.on, least=self.least)
        return why

    def _turned(self, press: Press, whose: str, key: str, on: bool) -> str | None:
        """Turn a switch, and return what the part that has it says of that. One that is not there
        any more, as on a message from before an update, turns nothing."""
        if whose == self.name:
            if key in self._kinds(press.job):
                self.bots.store.outbox.turn(press.job, key, on, "bot")
            return None
        feature = self.bots.features.get(whose)
        if feature is None or key not in {one for one, _, _ in feature.settings(press.job)}:
            return None
        desk = self.bots.desk(press.job, whose)
        return feature.turned(press._replace(desk=desk, data=""), key, on) if desk else None

    def _kinds(self, job: str) -> list[str]:
        """The kinds of message that something here tells of this job."""
        told = {kind for feature in self.bots.features.values() if feature.shows(job)
                for kind in feature.tells}
        return [kind for kind in KINDS if kind in told]

    def _screen(self, job: str) -> Screen:
        outbox = self.bots.store.outbox
        switches = [(self.name, kind, KINDS[kind].words, outbox.is_on(job, kind))
                    for kind in self._kinds(job)]
        switches += [(name, *switch) for name, feature in self.bots.features.items()
                     for switch in feature.settings(job)]
        rows = [(Button(f"{words}: {'on' if on else 'off'}",
                        f"{whose}:{key}:{'off' if on else 'on'}"),)
                for whose, key, words, on in switches]
        said = ("A press turns one on or off, for everybody on this bot." if rows else
                "This bot has nothing to switch.")
        more, buttons = self._beside(job, MOST - size(f"Settings\n{said}"),
                                     BUTTONS - 1 - len(rows))
        return Screen((Bold("Settings"), f"\n{said}{more}"), (*rows, *in_rows(buttons), (MENU,)))

    def _beside(self, job: str, room: int, places: int) -> tuple[str, list[Button]]:
        """What the parts say beside the switches, as much of it as one message has room for, and
        their buttons."""
        said, buttons = "", []
        for name, feature in self.bots.features.items():
            words, its = attempted(lambda: feature.beside(job),
                                   f"the part {name} of the bot of {job}") or ("", ())
            if words and size(f"{said}\n\n{words}") <= room:
                said += f"\n\n{words}"
            buttons += [one if one.of or one.copy or one.url else one._replace(of=name)
                        for one in its]
        return said, buttons[:max(0, places)]
