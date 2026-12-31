"""The menu of a bot, which has a button for each part, and what the bot says of itself: its help
and who somebody is."""

from __future__ import annotations

from jobos.server.bot.desk import PEOPLE
from jobos.server.bot.feature import (MENU, ROLES, TITLES, Bold, Button, Feature, Person, Press,
                                      Screen, in_rows)

COMMANDS = {"menu": "home:", "start": "home:", "help": "home:help", "whoami": "home:me",
            "status": "status:", "ping": "ping:", "people": "people:", "settings": "settings:"}
"""What somebody can type in the place of a button, each with the data of that button. Every other
word with a stroke in front opens the menu."""

MAY = {
    "owner": "You see everything that this bot shows, turn its switches, and say who may use it "
             "and as what.",
    "admin": "You see everything that this bot shows, turn its switches, and let in who reads "
             "along or looks after the computer.",
    "subscriber": "You see everything that this bot shows of the record, and change nothing.",
    "maintenance": "You hear when nothing is recorded, and see whether the computers answer. "
                   "Nothing of what was recorded is shown to you.",
}
"""What each role is told of itself."""

LAST = ("ping", "people", "settings")
"""Those parts of the bot whose buttons come after all others in the menu, in this order."""


def told_role(store, job: str, person: Person) -> None:
    """Have the bot tell somebody what they are on it now, and what they will see. It waits for a
    server that is not running for a day."""
    now = store.clock()
    store.outbox.add(job, PEOPLE, f"role:{person.number}:{person.role}:{now}", MENU.of,
                     ROLES[0], False, now + 86400.0,
                     Screen(("Your role on this bot of JobOS is ", Bold(TITLES[person.role]),
                             " now. ", MAY[person.role]), ((MENU,),)), only=person.number)


class Home(Feature):
    """The home menu. Any message that answers nothing opens it."""

    name = MENU.of
    least = "maintenance"

    def pressed(self, press: Press) -> Screen | str | None:
        if press.data == "cancel":
            press.desk.canceled(press.who)
            return Screen(("Canceled.",), ((MENU,),))
        if press.data == "help":
            return self._help(press.who)
        if press.data == "me":
            return self._me(press)
        return self._menu(press)

    def _title(self, job: str) -> str:
        return self.bots.store.job(job)["name"]

    def _menu(self, press: Press) -> Screen:
        press.desk.canceled(press.who)      # whoever goes back to the menu answers nothing any more
        features = self.bots.features
        buttons = [Button(features[name].label, of=name)
                   for name in (*(name for name in features if name not in LAST), *LAST)
                   if features[name].label and features[name].shows(press.job)
                   and press.who.may(features[name].needs(""))]
        buttons += [Button("Who am I", "me"), Button("Help", "help")]
        title = Bold(f"JobOS, {self._title(press.job)}")
        records = features["status"].line(press.job) if "status" in features else ""
        return Screen((title, f"\n{records}"), in_rows(buttons))

    def _me(self, press: Press) -> Screen:
        who = press.who
        return Screen(("You are ", Bold(who.name), f" (@{who.at})" if who.at else "",
                       ", and your role is ", Bold(TITLES[who.role]), ".\n\n", MAY[who.role]),
                      ((MENU,),))

    def _help(self, who: Person) -> Screen:
        return Screen((
            "This bot belongs to JobOS, which records the screen and the sound of a work computer. "
            "It answers the people who were let in, and nobody else.\n\n"
            "/menu opens the menu, and so does anything else that you write.\n"
            "/whoami says what your role is here.\n\n"
            "What is written here goes through Telegram, and Telegram can read it. What was "
            "sent stays in this chat until you delete it.",), ((MENU,),))
