"""Stand-ins for the functions of `jobos.server.rests` and of `jobos.server.forgetting` that a reply
needs, where the modules do not have them. What they answer is made of the records of the test."""

from jobos.server import scrub


def loose(text, texts):
    """The words with a digit or a capital that stand in none of the texts, but for the first."""
    there = " ".join(texts).casefold()
    words = [word.strip(".,:;!?") for word in text.split()]
    return [word for word in dict.fromkeys(words[1:]) if word.casefold() not in there
            and (word[:1].isupper() or any(sign.isdigit() for sign in word))]


def holds_a_secret(text):
    return scrub.cleaned([text]) != [text]


def forget(store, job, task, now, way):
    """Take out the words of the replies to one task, or of every one. -> of how many."""
    with store.transaction() as db:
        return db.execute("UPDATE drafts SET text = '', gone_at = ?1 WHERE job = ?2 AND "
                          "gone_at IS NULL AND (?3 IS NULL OR task = ?3)",
                          (now, job, task)).rowcount


def given(store, root, job, tasks, by):
    """The messages of the tasks, and what was said before and after them."""
    whole = [store.tasks.task(job, number) for number in tasks]
    asked = {one["message"] for one in whole}
    return {"tasks": [{"number": one["id"], "id": one["message"], "author": one["author"],
                       "text": one["asked"]["text"]} for one in whole],
            "said": [{"id": said["id"], "author": said["author"], "own": said["own"],
                      "text": said["text"]}
                     for said in (*whole[0]["earlier"], whole[0]["asked"], *whole[0]["later"])
                     if said["id"] not in asked],
            "open": [], "known": [], "style": "", "changed": [],
            "seen": max(said["id"] for said in (whole[0]["asked"], *whole[0]["later"]))}
