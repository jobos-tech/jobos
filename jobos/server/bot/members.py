"""The people of a bot, as the owner and the admins see and change them in the bot itself.

Whoever writes to the bot and has no role gets no answer. The owner and the admins get one message
about them, with a button for each role that the reader may give (`ask`). The part `People` has the
same for whoever is on the bot already: another role, taking them off, and for the owner handing the
bot over.

What somebody may change is decided in one place (`people.may_change`), once for the buttons that
are shown and again when one is pressed. Taking somebody off is asked before it is done. Handing the
bot over is asked twice, because whoever does it cannot take it back.
"""

from __future__ import annotations

from jobos.server import clock
from jobos.server.bot import menu, people, times
from jobos.server.bot.desk import PEOPLE, Desk
from jobos.server.bot.feature import (MENU, ROLES, TITLES, Bold, Button, Feature, Person, Press,
                                      Screen, in_rows)
from jobos.server.refused import Refused

NAME = "people"

SEES = {
    "owner": "sees everything that this bot shows, turns its switches, and says who may use it and "
             "as what",
    "admin": "sees everything that this bot shows, turns its switches, and lets others in",
    "subscriber": "sees everything that this bot shows of the record, and changes nothing",
    "maintenance": "hears when nothing is recorded and sees whether the computers answer, and is "
                   "shown nothing of what was recorded",
}
"""What each role means, for whoever gives it. They are told it themselves in `menu.MAY`."""

WHAT = "What may they be here?\n\n" + "\n".join(
    f"{TITLES[role]}: {SEES[role]}." for role in ("subscriber", "maintenance"))

BACK = (Button("People"), MENU)

MOST = 30
"""How many people have a button of their own at the most, on one screen."""


def ask(desk: Desk, number: int, name: str, at: str) -> None:
    """Tell the owner and the admins that somebody without a role wrote to the bot, and ask what
    they are to be."""
    now = desk.store.clock()
    desk.tell(PEOPLE, f"wrote:{number}:{now}", Screen(
        (f"{people.called(name, at)} wrote to this bot and has no role, so there was no answer. "
         f"{WHAT}",), _roles(number)), least="admin", until=now + people.KNOWN)


def _roles(number: int) -> tuple[tuple[Button, ...], ...]:
    """A button for each role that somebody can be given who has none, and one for none. Whoever may
    not give a role is not shown its button (`People.needs`)."""
    return in_rows([*(Button(TITLES[role], f"let:{number}:{role}") for role in reversed(ROLES)
                      if role != "owner"), Button("No", f"no:{number}")])


class People(Feature):
    """Who is on the bot and as what."""

    name = NAME
    label = "People"
    least = "admin"
    tells = (PEOPLE,)

    def needs(self, data: str) -> str:
        what, _, rest = data.partition(":")
        is_owners = what in ("over", "sure", "hand") or rest.partition(":")[2] == "admin"
        return "owner" if is_owners else self.least

    def pressed(self, press: Press) -> Screen | str | None:
        what, _, rest = press.data.partition(":")
        number, _, role = rest.partition(":")
        if what == "wrote":
            return self._wrote(press)
        if not number.isdecimal():
            return self._all(press)
        there = self.bots.store.people.person(press.job, int(number))
        of_a_stranger = {"from": self._stranger, "let": self._let, "no": self._no}.get(what)
        of_one = {"one": self._one, "role": self._role, "off": self._off, "out": self._out,
                  "over": self._over, "sure": self._sure, "hand": self._hand}.get(what)
        try:
            if of_a_stranger:
                return of_a_stranger(press, int(number), role, there)
            if of_one:
                return of_one(press, there, role) if there else "They are not on this bot any more."
        except Refused as refused:
            said = str(refused)
            return f"{said[0].upper()}{said[1:]}."
        return self._all(press)

    # Whom there is

    def _all(self, press: Press) -> Screen:
        store = self.bots.store
        listed = store.people.all(press.job)
        lines = [f"{_named(one)}: {TITLES[one.role]}"
                 + (", has blocked the bot" if one.blocked else "") for one in listed]
        buttons = [Button(_short(one.name), f"one:{one.number}") for one in listed
                   if _changes(press.who, one)][:MOST]
        wrote = store.people.strangers(press.job)
        more = (Button(f"Who wrote to the bot: {len(wrote)}", "wrote"),) if wrote else ()
        return Screen((
            Bold("People on this bot"), "\n", "\n".join(lines),
            "\n\nTo let somebody in, have them open "
            f"{people.link(store.people.bot(press.job).name)} and press Start. You are asked then "
            "what they may be."), (*in_rows(buttons), more, (MENU,)))

    def _wrote(self, press: Press) -> Screen:
        store = self.bots.store
        by, now = clock.of(store, press.job), store.clock()
        wrote = store.people.strangers(press.job)[:MOST]
        if not wrote:
            return Screen(("Nobody without a role wrote to this bot in the last seven days.",),
                          (BACK,))
        lines = [f"{people.called(one.name, one.at)}, {times.written(by, one.last_at, now)}"
                 for one in wrote]
        return Screen((Bold("Who wrote to this bot"), "\nThey have no role and got no answer. This "
                       "list has the last seven days.\n\n", "\n".join(lines)),
                      (*in_rows(Button(_short(one.name), f"from:{one.number}") for one in wrote),
                       BACK))

    # Whoever has no role

    def _stranger(self, press: Press, number: int, _: str, there: Person | None) -> Screen | str:
        found = self._found(press.job, number)
        if there or found is None:
            return _has_role(there) if there else "They are not on this list any more."
        return Screen((f"{people.called(found.name, found.at)} has no role. {WHAT}",),
                      (*_roles(number), BACK))

    def _let(self, press: Press, number: int, role: str, there: Person | None) -> Screen | str:
        """Give somebody their first role. Where another admin was faster, theirs stays."""
        if there:
            self._show(press, Screen((_has_role(there),), (BACK,)))
            return _has_role(there)
        return self._given(press, self.bots.store.people.give(press.job, press.who.role, number,
                                                              role, "bot"))

    def _found(self, job: str, number: int) -> people.Stranger | None:
        return next((one for one in self.bots.store.people.strangers(job)
                     if one.number == number), None)

    def _no(self, press: Press, number: int, _: str, there: Person | None) -> Screen | str:
        if there:
            return _has_role(there)
        found = self._found(press.job, number)
        who = people.called(found.name, found.at) if found else "Whoever wrote"
        return Screen((f"{who} was not let in, and is not told so. You are not asked about them "
                       "again for a week.",), (BACK,))

    # Whoever has one

    def _one(self, press: Press, there: Person, _: str) -> Screen:
        """Somebody, with what the one who looks may make of them."""
        buttons = [Button(f"Make {people.AS[role]}" if role != "maintenance" else TITLES[role],
                          f"role:{there.number}:{role}") for role in reversed(ROLES)
                   if role != there.role and people.may_change(press.who.role, there.role, role)]
        if people.may_change(press.who.role, there.role, None):
            buttons.append(Button("Take off the bot", f"off:{there.number}"))
        if there.role != "owner":           # and the owner alone is shown this one (`needs`)
            buttons.append(Button("Hand the bot over", f"over:{there.number}"))
        return Screen((Bold(_named(there)), f" is {people.AS[there.role]}: {SEES[there.role]}."),
                      (*in_rows(buttons), BACK))

    def _role(self, press: Press, there: Person, role: str) -> Screen:
        return self._given(press, self.bots.store.people.give(press.job, press.who.role,
                                                              there.number, role, "bot"))

    def _given(self, press: Press, there: Person) -> Screen:
        menu.told_role(self.bots.store, press.job, there)
        press.desk.wake()
        return Screen((_has_role(there)[:-1], " now, and is told so."), (BACK,))

    def _off(self, press: Press, there: Person, _: str) -> Screen:
        if not people.may_change(press.who.role, there.role, None):
            return self._one(press, there, "")
        return Screen(("Take ", Bold(_named(there)), " off this bot? It shows and tells them "
                       "nothing any more."),
                      ((Button("Yes, take them off", f"out:{there.number}"),
                        Button("No", f"one:{there.number}")),))

    def _out(self, press: Press, there: Person, _: str) -> Screen:
        self.bots.store.people.give(press.job, press.who.role, there.number, None, "bot")
        return Screen((f"{_named(there)} is not on this bot any more. What it has sent them stays "
                       "in their chat.",), (BACK,))

    # Handing the bot over

    def _over(self, press: Press, there: Person, _: str) -> Screen:
        return Screen(("Hand this bot over to ", Bold(_named(there)), "? They are its owner then: "
                       "they say who may use it, and can take you off it. You are an admin."),
                      ((Button("Yes", f"sure:{there.number}"),
                        Button("No", f"one:{there.number}")),))

    def _sure(self, press: Press, there: Person, _: str) -> Screen:
        return Screen(("You cannot take this back. Only ", Bold(_named(there)), " could hand the "
                       "bot to you again. Hand it over?"),
                      ((Button("Hand it over", f"hand:{there.number}"),
                        Button("No", f"one:{there.number}")),))

    def _hand(self, press: Press, there: Person, _: str) -> None:
        now = self.bots.store.people.hand_over(press.job, press.who.role, there.number, "bot")
        menu.told_role(self.bots.store, press.job, now)
        # The press took an owner, and who reads this is an admin by now.
        self._show(press, Screen((f"{_named(now)} is the owner of this bot now, and you are an "
                                  "admin.",), ((MENU,),)))
        press.desk.wake()

    def _show(self, press: Press, screen: Screen) -> None:
        press.desk.show(press.who, screen, on=press.on, least=self.least)


def _changes(who: Person, there: Person) -> bool:
    """Whether somebody may make anything else of another one than they are."""
    return any(people.may_change(who.role, there.role, role) for role in (None, *ROLES))


def _has_role(there: Person) -> str:
    return f"{_named(there)} is {people.AS[there.role]}."


def _named(one: Person) -> str:
    name = one.name or "Somebody without a name"
    return f"{name} (@{one.at})" if one.at else name


def _short(name: str) -> str:
    """A name for a button."""
    name = name or "Somebody without a name"
    return name if len(name) <= 30 else f"{name[:29]}…"
