"""Connecting a bot to a job: from the token that @BotFather gives to the person who says "that is
me".

A bot answers its people alone, so it has none before somebody is its owner. Whoever has the token
asks Telegram who writes to the bot (`Connecting.look`), and the person at the computer says which
of them they are (`Connecting.confirm`). No number and no code is typed on a phone for that.

Until then the token is in the memory of this process alone, and the records have nothing of the
bot. So a server that runs beside the command does not ask for the same messages, of which Telegram
gives each to one reader.
"""

from __future__ import annotations

import logging

from jobos import files, paths
from jobos.server.bot import people
from jobos.server.bot.desk import attempted
from jobos.server.bot.feature import MENU, ROLES, Bold, Person, Screen
from jobos.server.bot.telegram import Telegram, TelegramError, checked
from jobos.server.refused import Refused

LASTS = 15 * 60.0
"""For how many seconds somebody is waited for. Connecting can be begun again."""

LOOK = 20
"""For how many seconds Telegram holds a request while nobody writes."""

COMMANDS = (("menu", "Open the menu"), ("status", "Whether it records"),
            ("ping", "Whether the server and the computers answer"),
            ("whoami", "What your role is"), ("help", "What this bot does"))
"""What Telegram offers behind the stroke beside the message field."""

ANOTHER = ("another program reads this bot already, such as a Hermes to which you gave the same "
           "token, and Telegram gives each message to one reader. JobOS needs a bot of its own: "
           "make another one with @BotFather")

log = logging.getLogger("jobos.server.bot")


class Connecting:
    """A bot whose token was given and whose owner is not known yet."""

    def __init__(self, store, dirs: paths.Dirs, job: str, token: str, address: str | None = None):
        """Ask Telegram whose token this is. Raises `ValueError` for what is no token, and `Refused`
        where the job has a bot, where the bot is that of another job, where another program reads
        it, and where Telegram does not know the token or is not to be reached."""
        self.store = store
        self.job = free(store, job)
        self._dirs = dirs
        self._token = checked(token)
        self._first = 0
        self._seen: set[int] = set()
        self.telegram = Telegram(self._token, address)
        try:
            me = self._call("getMe")
            self.number, self.name = me["id"], me["username"]
            for bot in store.people.bots():
                if bot.number == self.number:
                    raise Refused(409, "bot_of_another_job", f"@{self.name} is the bot of "
                                  f"{bot.job} already, and each job needs one of its own")
            if self._call("getWebhookInfo").get("url"):
                raise Refused(409, "read_by_another", ANOTHER)
        except BaseException:
            self.close()
            raise

    @property
    def link(self) -> str:
        """Where the person presses Start."""
        return f"https://t.me/{self.name}"

    def look(self, wait: int = LOOK) -> list[Person]:
        """Who has written to the bot since the last look, each of them once, after `wait` seconds
        at the most. Raises `Refused` as `__init__` does."""
        found = {}
        for update in self._call("getUpdates", seconds=wait + 20.0, offset=self._first,
                                 timeout=wait, allowed_updates=["message"]):
            self._first = update["update_id"] + 1
            message = update.get("message") or {}
            if (message.get("chat") or {}).get("type") == "private":
                number, name, at = people.sender(message["from"])
                if number not in self._seen:
                    found[number] = Person(number, name, "owner", at)
        self._seen |= found.keys()
        return list(found.values())

    def confirm(self, owner: Person, way: str = "command") -> None:
        """The bot is the job's from now on, and this person its owner. Raises `Refused` where the
        job got another bot meanwhile."""
        file = people.token_file(self._dirs, self.job)
        free(self.store, self.job)
        files.private_dir(file.parent)
        files.write_atomic(file, self._token + "\n", private=True)
        try:
            self.store.people.connect(self.job, self.number, self.name, owner, self._first, way)
        except BaseException:
            files.remove(file)
            raise
        # The bot works without what comes here, so a network that goes away now takes nothing back.
        attempted(lambda: self.telegram.call("setMyCommands", commands=[
            {"command": word, "description": about} for word, about in COMMANDS]),
            f"the list of commands of the bot of {self.job}")

    def welcome(self, bots, owner: Person) -> None:
        """Say on the owner's phone that it is done. `bots` is a `jobos.server.bot.bots.Bots`."""
        desk = bots.desk(self.job, MENU.of)
        if desk:
            desk.show(owner, Screen(("This is the bot of ", Bold(self.store.job(self.job)["name"]),
                                     " in JobOS, and you are its owner."), ((MENU,),)),
                      least=ROLES[0])

    def close(self) -> None:
        self.telegram.close()

    def _call(self, method: str, **fields):
        try:
            return self.telegram.call(method, **fields)
        except TelegramError as error:
            if error.status == 409:
                raise Refused(409, "read_by_another", ANOTHER) from None
            if error.status in (401, 404):
                raise Refused(400, "no_such_bot", "Telegram does not know this token: copy it from "
                                                  "@BotFather again, from its first digit to its "
                                                  "last letter") from None
            raise Refused(502, "no_telegram", error.said) from None


def free(store, job: str) -> str:
    """The job where it has no bot. Raises `Refused` where it has one, and `StoreError` where there
    is no such job."""
    slug = store.job(job)["slug"]
    there = store.people.bot(slug)
    if there:
        raise Refused(409, "has_bot", f"{slug} has the bot @{there.name} already. "
                                      f"`jobos server bot disconnect {slug}` takes it away")
    return slug


def disconnect(store, dirs: paths.Dirs, job: str, way: str = "command") -> bool:
    """Take a job's bot away, with its people and its token. Returns whether there was one. The bot
    itself stays at Telegram, where whoever made it can delete it."""
    slug = store.job(job)["slug"]
    there = store.people.disconnect(slug, way)
    return files.remove(people.token_file(dirs, slug)) or there
