"""What the commands say of the replies to colleagues that lose their words
(`jobos.server.forgetting`)."""

from __future__ import annotations

from jobos.server import engines


def losing(lost: dict, on: str) -> list[str]:
    """What goes of the replies and of what was said of their tasks, in a sentence for each of the
    two that has something. `lost` has `replies`, `of` and `tasks` as `forgetting.gone_with` gives
    them, and `on` is what they rest on."""
    said, replies = [], lost.get("replies", 0)
    if replies:
        of, one = lost["of"], replies == 1
        said.append(f"{words_lost(replies)}, because {'it rests' if one else 'they rest'} on {on}. "
                    f"{'Its' if one else 'Their'} {_tasks_stay(of)}")
    if tasks := lost.get("tasks"):
        said.append(f"What was said of {_tasks(tasks)} goes, because it rests on {on}. "
                    f"The {_tasks_stay(tasks)}")
    return said


def words_lost(replies: int) -> str:
    """That so many replies lose their words, as a part of a sentence."""
    return "1 reply loses its words" if replies == 1 else f"{replies} replies lose their words"


def said_lost(tasks: list[int]) -> str:
    """That what was said of these tasks goes, as a part of a sentence."""
    return f"what was said of {_tasks(tasks)} goes"


def _tasks(tasks: list[int]) -> str:
    return f"{len(tasks)} task{'' if len(tasks) == 1 else 's'}"


def _tasks_stay(tasks: list[int]) -> str:
    return (f"{'task stays' if len(tasks) == 1 else 'tasks stay'}: "
            f"{engines._and([str(number) for number in tasks])}.")
