"""The autopilot of a job in its bot, for the owner and the admins: what needs them, what the agent
is at, what waits for it and why, and what was decided.

What stands there, how it stands and what can be done about it now is what the page has too
(`jobos.server.autopilot_view`). A press calls what the page calls for the same button, and what
that refuses is said in its words. What hands work to the agent, takes work from it, closes a task
or lets the agent take a step is asked once more.

A yes to a step is the owner's alone, because with it the agent does something in their name that
reaches others. An admin has no button for it, and a yes that they type as an answer goes to nobody.
Everything else is for both.

The part that shows the tasks has a button of this one at each task (`offers`).

Telegram keeps what goes through it. So what is secret in the words of a chat and of the agent is
left out, and what the person typed for their agent is not shown again. A reply that the agent wrote
is changed and copied in the part that shows the tasks.

The bot tells the same people what the agent asks and, without a sound, what came of its work
(`telling_work.for_the_bot`). It does so where it is the place at which the person is told of a
reply, which the part that shows the tasks knows (`Looks.bot_tells`).
"""

from __future__ import annotations

import secrets

from jobos.server import autopilot, autopilot_view, clock, rests, telling, telling_work
from jobos.server.bot.feature import MENU, Bold, Button, Feature, Press, Screen, in_rows
from jobos.server.refused import Refused
from jobos.server.tasks import PREVIEW, TasksError

PAGE = 8
"""How many tasks one message lists."""

LINES = 15
"""How many lines of the log one message has."""

WAITS = 1800.0
"""For how many seconds the bot waits for the words of an answer."""

TOLD_WITHIN = 86400.0
"""For how many seconds a message waits for the network. The agent waits for its answer as long."""

ON_A_BUTTON = 24
"""How many characters of a name stand on a button."""

LISTS = {"needs": "Needs you", "working": "Being worked", "waits": "Waits", "later": "Later"}
"""The lists of the view that stand here, by their word there, each with its heading."""

BUTTONS = {"answer": "Answer", "yes": "Yes, to this step", "no": "No", "done": "Done",
           "stop": "Stop", "first": "First", "keep": "Not for the agent",
           "rank": "Priority and size", "open": "Open again"}
"""What stands on a button, by the first word of its data."""

SURE = {
    "work": ("Have your agent work it? It has every tool that it has in a chat with you.",
             "Yes, have it worked", "No"),
    "done": ("Is it done?", "Yes, it is done", "No"),
    "stop": ("Take it from your agent? What is half done then stays so.", "Yes, stop it", "No"),
    "yes": ("Your agent takes the step with your yes.", "Yes, take the step", "No, not yet")}
"""What is asked once more: the question, and what stands on the buttons for a yes and a no."""

OF_A_TURN = ("answer", "yes", "no", "stop")
"""The words of a button with which the number of a turn goes. With the others goes that of a
task."""

ASKS = {"answer": "Write your answer to your agent here. It goes on in the same chat.",
        "words": "Write here what your agent is to know with it. It gets the task with that."}
"""What the bot says when it waits for words."""

RANKS = {"urgency": (("urgent", "high"), ("normal", "low")),
         "size": (("small", "medium", "large"),)}
"""The words for how urgent and how large a task is, as rows of buttons."""

NO_WORDS = "Your agent gets words. Write them here."

THEIRS = ("A yes to this step is for the owner of this bot, because with it your agent does what "
          "reaches others. Nothing was sent to your agent. Press Answer to write something else.")

BEGINS = ("To hand a task to your agent, open it under Tasks and choose Have it worked.")


class Autopilot(Feature):
    """The lists, a card for each task in them, and the log."""

    name = "auto"
    label = "Autopilot"
    least = "admin"
    tells = ("asks",)

    def shows(self, job: str) -> bool:
        return self.bots.store.autopilot.is_on(job)

    def needs(self, data: str) -> str:
        return "owner" if data.partition(":")[0] == "yes" else self.least

    def pressed(self, press: Press) -> Screen | str | None:
        what, number, more = (*press.data.split(":"), "", "")[:3]
        job, number, task = press.job, int(number) if number.isdecimal() else 0, 0
        if what == "log":
            return self._log(job)
        if what not in ("show", "work", "words", *BUTTONS, *RANKS):
            return self._list(job, number)
        try:
            task = self.bots.store.autopilot.shown(job, number)["task"] if what in OF_A_TURN \
                else number
            if what in ("answer", "yes"):       # what was answered meanwhile is asked no more
                self.bots.store.autopilot.question(job, number)
            if what in ASKS:
                return self._ask(press, what, number)
            if what in ("show", "rank") or what in SURE and more != "sure":
                return self._card(job, task, what)
            self._does(job, what, number, more)
        except (Refused, TasksError) as no:
            press.desk.show(press.who, self._there(job, task), on=press.on, least=self.least)
            return _sentence(no)
        return self._card(job, task)

    def _does(self, job: str, what: str, number: int, more: str) -> None:
        """What the button of the page with this word does."""
        store = self.bots.store
        pilot, taking = store.autopilot, store.taking
        if what in ("yes", "no"):
            pilot.answer(job, number, what, "bot")
        elif what == "stop":
            pilot.stop(job, number, "bot")
        elif what == "work":
            pilot.hand_over(job, number, None, "bot")
        elif what == "done":
            store.tasks.close(job, number, "done", "", "bot")
        elif what == "open":
            store.tasks.mine(job, number, "bot")
        elif what == "first":
            taking.first(job, number, "bot")
        elif what == "keep":
            taking.keep(job, number, "bot")
        else:
            taking.rank(job, number, "bot", **{what: more})

    # Words for the agent

    def _ask(self, press: Press, what: str, number: int) -> Screen | None:
        """Have the next message of the person be the answer to a question, or what they say with a
        task that they hand over."""
        press.desk.ask(press.who, f"{what}:{number}", ASKS[what], seconds=WAITS, least=self.least)
        return None

    def said(self, press: Press, text: str, picture: bytes | None) -> Screen | None:
        what, _, number = press.what.partition(":")
        job, pilot = press.job, self.bots.store.autopilot
        if not text:
            press.desk.ask(press.who, press.what, NO_WORDS, seconds=WAITS, least=self.least)
            return None
        task = int(number)
        try:
            if what == "words":
                pilot.hand_over(job, task, text, "bot")
            else:
                turn = pilot.shown(job, task)
                task = turn["task"]
                if turn["step"] and autopilot._is_yes(text) and not press.who.may("owner"):
                    return Screen((THEIRS,), ((self._to(task), MENU),))
                pilot.answer(job, turn["turn"], text, "bot")
        except (Refused, TasksError) as no:
            return Screen((_sentence(no),), ((self._to(task),), BACK))
        return self._card(job, task)

    @staticmethod
    def _to(task: int) -> Button:
        return Button(f"Task {task}", f"show:{task}")

    # The lists

    def _there(self, job: str, task: int) -> Screen:
        """The card of a task, or the lists where the job has no such task."""
        try:
            return self._card(job, task)
        except (Refused, TasksError):
            return self._list(job)

    def _list(self, job: str, first: int = 0) -> Screen:
        """How the autopilot stands, and a page of what the lists have, from the `first` on."""
        store = self.bots.store
        by, now = clock.of(store, job), store.clock()
        seen = autopilot_view.seen(store, job)
        listed = [(f"{says} \u00b7 {len(seen[name])}", one) for name, says in LISTS.items()
                  for one in seen.get(name, ())]
        first = first if first < len(listed) else 0
        here = listed[first:first + PAGE]
        lines, buttons = self._lines(job, [one for _, one in here])
        parts = [Bold("Autopilot"), "\n" + " ".join(
            _timed(one["says"], one["at"], by, now) for one in seen["how"])]
        heading = ""
        for (says, _), line in zip(here, lines):
            if says != heading:
                heading = says
                parts += ["\n\n", Bold(says)]
            parts.append(f"\n{line}")
        if not listed:
            parts.append("\n\nNothing needs you now, and nothing waits.")
            parts.append(f" {BEGINS}" if seen["on"] else "")
        turns = [Button("Back", f"list:{max(0, first - PAGE)}")] if first else []
        if first + PAGE < len(listed):
            turns.append(Button("More", f"list:{first + PAGE}"))
        return Screen(tuple(parts), (*in_rows(buttons), tuple(turns),
                                     (Button("The log", "log"), MENU)))

    def _lines(self, job: str, entries: list[dict]) -> tuple[list[str], list[Button]]:
        """For each entry who asked what and how it stands, and the button that opens its card."""
        store = self.bots.store
        by, now = clock.of(store, job), store.clock()
        tasks = rests.listed(store, job, [store.tasks.task(job, one["task"]) for one in entries],
                             PREVIEW)
        lines = [f"{telling_work._whose(task)} {telling._quoted(task['text'], telling.FIRST)}\n"
                 f"{_timed(one['says'], one['at'], by, now)}" for one, task in zip(entries, tasks)]
        return lines, [Button(f"{task['id']} {telling._line(task['author'], ON_A_BUTTON)}".strip(),
                              f"show:{task['id']}") for task in tasks]

    def _log(self, job: str) -> Screen:
        store = self.bots.store
        by, now, log = clock.of(store, job), store.clock(), store.autopilot.log(job, LINES)
        looks = rests._cleaned([line["agent_says"] for line in log], rests.secrets(store, job))
        lines = [f"\n{telling._when(line['at'], by, now)}  "
                 f"{'Task {}: '.format(line['task']) if line['task'] else ''}{line['says']}"
                 f"{telling_work.beside(words, telling.FIRST)}" for line, words in zip(log, looks)]
        return Screen((Bold("The log"), *lines, f"\n\njobos server autopilot {job} log has every "
                       "line of the last ninety days."), (BACK,))

    # A card

    def _entry(self, job: str, task: dict) -> dict:
        """What the lists have of a task or, where it is in none of them, the last turn at it."""
        seen = autopilot_view.seen(self.bots.store, job)
        for name in LISTS:
            for one in seen.get(name, ()):
                if one["task"] == task["id"]:
                    return one
        last = self.bots.store.autopilot.at(job, task) or {"turn": None, "can": []}
        closed = task["state"] == "closed"
        return {**(last["turn"] or {"turn": None, "says": "", "at": None}),
                "over": f"Task {task['id']} is {'closed' if closed else 'not with your agent'}.",
                "can": ["open"] if closed else last["can"]}

    def _card(self, job: str, number: int, what: str = "") -> Screen:
        """A task with what the agent did there and what can be done about it. `what` is the word of
        `SURE` about which the person is asked once more, or `rank`."""
        store = self.bots.store
        kept, by, now = store.tasks.task(job, number), clock.of(store, job), store.clock()
        if kept["part_of"] is not None:         # it goes where that one goes
            return self._card(job, kept["part_of"], what)
        one = self._entry(job, kept)
        parts = ["\n".join(telling._head(store.job(job), telling._clean(store, job, kept), by,
                                         now))]
        stands = _stands(store, job, one, by, now)
        if stands:
            parts.append("\n\n" + "\n".join(stands))
        if "over" in one:
            parts.append(f"\n\n{one['over']}")
        about = one["turn"] if what in OF_A_TURN else kept["id"]
        if what in SURE:
            asks, yes, no = SURE[what]
            more = ((Button("Say something with it", f"words:{about}"),),) if what == "work" else ()
            return Screen((*parts, "\n\n", Bold(asks)), (
                (Button(yes, f"{what}:{about}:sure"), Button(no, f"show:{kept['id']}")), *more))
        if what == "rank":
            return Screen(tuple(parts), (*(
                tuple(Button(word.capitalize(), f"{name}:{kept['id']}:{word}") for word in row)
                for name, rows in RANKS.items() for row in rows), (self._to(kept["id"]),)))
        return Screen(tuple(parts), (*in_rows(_buttons(one, kept["id"])), BACK))

    # What the bot tells

    def look(self, desk) -> None:
        store = self.bots.store
        # Whether the bot tells is known where a server has the part that shows the tasks.
        tells = getattr(store.looks, "bot_tells", None)
        told = telling_work.for_the_bot(store, desk.job, store.clock(), desk.since) \
            if tells is not None and tells(desk.job) else None
        if told is None:
            return
        screens = [(self._told(desk.job, "Your agent asks you {} things.", told["asks"]), False),
                   (Screen((" ".join(told["says"]),), (BACK,)) if told["says"] else None, False),
                   (self._told(desk.job, "Since the last message:", told["ended"]), True)]
        for screen, quiet in screens:
            if screen is not None:      # it is noted as told, so nothing of it comes twice
                desk.tell("asks", secrets.token_hex(8), screen, least=self.least,
                          until=store.clock() + TOLD_WITHIN, quiet=quiet)

    def _told(self, job: str, heading: str, tasks: list[int]) -> Screen | None:
        """The message about these tasks: the card of one, and a list of several."""
        if len(tasks) <= 1:
            return self._card(job, tasks[0]) if tasks else None
        kept = self.bots.store.tasks
        lines, buttons = self._lines(job, [
            {**self._entry(job, kept.task(job, task)), "task": task} for task in tasks[:PAGE]])
        more = [f"\nand {len(tasks) - PAGE} more"] if len(tasks) > PAGE else []
        return Screen((Bold(heading.format(len(tasks))), *(f"\n{line}" for line in lines), *more),
                      (*in_rows(buttons), BACK))


BACK = (Button("Autopilot"), MENU)


def _sentence(no: Exception) -> str:
    """What the records refuse, as a sentence that stands alone."""
    text = str(no)
    return telling._sentence(f"{text[:1].upper()}{text[1:]}")


def _timed(says: str, at: float | None, by: clock.Clock, now: float) -> str:
    return says if at is None else says.replace("{at}", telling._when(at, by, now))


def _stands(store, job: str, one: dict, by: clock.Clock, now: float) -> list[str]:
    """The lines about an entry: how it stands, what the agent said, and what gives it its place."""
    if not one["says"]:
        return []
    words = telling_work.said(store, job, one["turn"]) if one["turn"] else []
    lines = telling_work.lines({"says": one["says"], "at": one["at"], "words": words}, by, now)
    if one.get("step") and "answer" in one["can"]:
        lines.append("Nothing of it happens before the owner of this bot says yes.")
    if one.get("urgency"):
        lines.append(f"Priority {one['urgency']}, size {one['size']}."
                     f"{telling._by(one, by, now) and f' To be done{telling._by(one, by, now)}.'}"
                     f"{' You put it first.' if one['first'] else ''}")
    return lines


def offers(store, job: str, task: dict) -> list[Button]:
    """The button for the card of a task in the part that shows the tasks: have it worked or, where
    the agent is at it or asks something, the way to its card here. There is none where nothing can
    be done, as at a task that is off the list and while the autopilot is off."""
    there = store.autopilot.at(job, task)
    if there is None:
        return []
    for word, says in (("answer", "What the agent asks"), ("stop", "What the agent does")):
        if word in there["can"]:
            return [Button(says, f"show:{task['id']}", of=Autopilot.name)]
    return [_work(there["turn"], task["id"])] if "work" in there["can"] else []


def _work(again, task: int) -> Button:
    return Button("Have it worked again" if again else "Have it worked", f"work:{task}",
                  of=Autopilot.name)


def _buttons(one: dict, task: int) -> list[Button]:
    """The buttons of a card: one for each word in `can`, and for a question with a step a yes and a
    no beside the answer. That of the part of the tasks is left out where the bot has no such
    part."""
    found = []
    for word in one["can"]:
        if word == "reply":
            found.append(Button("The reply", f"show:{task}", of="tasks"))
        elif word == "work":
            found.append(_work(one["turn"], task))
        else:
            words = ("answer", "yes", "no") if word == "answer" and one["step"] else (word,)
            found += [Button(BUTTONS[one_word], f"{one_word}:"
                             f"{one['turn'] if one_word in OF_A_TURN else task}")
                      for one_word in words]
    return found
