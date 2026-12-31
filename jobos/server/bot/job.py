"""What the person set for a job, in its bot: each switch, the looks a day, and how they write.

`job_settings.KINDS` is the one place that knows the settings, their words and their rules. One that
is added there is shown here by itself. `ELSEWHERE` has those that are set on the page alone, and a
setting that is a list is one of them: nobody types a list on a phone.

A press changes what the same field of the page changes, by the same call (`JobSettings.change`),
and the record of changes says that it was the bot. The button of a switch says what a press makes
of it, so one on an old message does that and nothing else. A text is saved with the revision that
the person was shown. Where something was set in between, nothing is written, and they are shown
what holds now.

This is a screen of its own, which a button in Settings opens. What a switch does and what it costs
stands above its button, as on the page.
"""

from __future__ import annotations

from jobos.server.bot.feature import MENU, Bold, Button, Exact, Feature, Press, Screen, in_rows
from jobos.server.job_settings import KINDS, Kind
from jobos.server.refused import Refused

ELSEWHERE = ("zone", "description", "person", "others")

WAITS = 900.0
"""For how many seconds what the person writes next is the setting that they opened."""

CLEARS = "-"
"""What a person writes for a setting that is to be as it was before anybody set it."""

NO_WORDS = "That has no words."

CHANGED = "The settings were changed while you wrote, so nothing was saved."

BACK = (Button("Settings", of="settings"), MENU)


class JobSettings(Feature):
    name = "job"
    least = "admin"

    def beside(self, job: str) -> tuple[str, tuple[Button, ...]]:
        return "", (Button("Settings of the job"),)

    def pressed(self, press: Press) -> Screen | None:
        what, _, name = press.data.partition(":")
        kind = KINDS.get(name) if name in self._names(press.job) else None
        if kind is not None and kind.switch and what in ("on", "off"):
            self.bots.store.job_settings.change(press.job, {name: what == "on"}, "bot")
        elif kind is not None and not kind.switch and what == "set":
            self._ask(press, name)
            return None
        return self._screen(press.job)

    def said(self, press: Press, text: str, picture: bytes | None) -> Screen | None:
        name, _, revision = press.what.partition(":")
        if name not in self._names(press.job):      # the server was updated since
            return self._screen(press.job)
        text = (text or "").strip()
        if not text:
            self._ask(press, name, NO_WORDS)
            return None
        try:
            self.bots.store.job_settings.change(
                press.job, {name: None if text == CLEARS else text}, "bot", int(revision))
        except Refused as refused:
            self._ask(press, name, CHANGED if refused.code == "changed_since" else
                      f"{_capital(str(refused))}.")
            return None
        return self._screen(press.job)

    def _names(self, job: str) -> list[str]:
        """The settings that are shown here. As on the page, the looks a day are there once an agent
        has asked for work: to anybody else they say nothing."""
        store = self.bots.store
        asks = store.looks.today(job, store.clock())["asked_at"] is not None
        return [name for name, kind in KINDS.items()
                if name not in ELSEWHERE and not isinstance(kind.empty, list)
                and (asks or name != "looks")]

    def _screen(self, job: str) -> Screen:
        settings = self.bots.store.job_settings.all(job)
        parts, switches, texts = [Bold("Settings of the job")], [], []
        for name in self._names(job):
            kind, value = KINDS[name], settings[name]
            parts += ["\n\n", Bold(_capital(kind.words)), ": "]
            if kind.switch:
                parts.append("on" if value else "off")
                switches.append((Button(f"Turn {'off' if value else 'on'}: {kind.words}",
                                        f"{'off' if value else 'on'}:{name}"),))
            else:
                parts.append(_shown(value))
                texts.append(Button(_capital(kind.words), f"set:{name}"))
            parts.append(f"\n{kind.about}")
        parts.append("\n\nThe rest is set on the page of JobOS, or with jobos server job set "
                     f"{job}.")
        return Screen(tuple(parts), (*switches, *in_rows(texts), BACK))

    def _ask(self, press: Press, name: str, why: str = "") -> None:
        """Have the next message of the person be this setting, and show them what it is now. `why`
        says what was wrong with the last one."""
        settings, kind = self.bots.store.job_settings, KINDS[name]
        revision = settings.revision(press.job)     # before the value, as in `JobSettings.shown`
        value = settings.all(press.job)[name]
        words = (*((f"{why}\n\n",) if why else ()), Bold(_capital(kind.words)), ": ",
                 _shown(value), f"\n{kind.about}\n\nWrite it here. {_clears(kind)}")
        press.desk.ask(press.who, f"{name}:{revision}", Screen(words), seconds=WAITS,
                       least=self.least)


def _shown(value: object) -> str:
    """The value of a setting. A text can be copied by a tap, to change a word of it."""
    return "not set" if value in ("", None) else Exact(value) if isinstance(value, str) else \
        str(value)


def _clears(kind: Kind) -> str:
    """What a person writes who wants the setting as JobOS is shipped."""
    return f"A single {CLEARS} clears it." if kind.empty in ("", None) else \
        f"A single {CLEARS} makes it {kind.empty} again."


def _capital(words: str) -> str:
    return words[:1].upper() + words[1:]
