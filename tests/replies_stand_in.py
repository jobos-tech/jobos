"""A stand-in for the function of `jobos.server.forgetting` that takes the words out of replies,
where the module does not have it."""


def forget(store, job, task, now, way):
    """Take out the words of the replies to one task, or of every one. -> of how many."""
    with store.transaction() as db:
        return db.execute("UPDATE drafts SET text = '', gone_at = ?1 WHERE job = ?2 AND "
                          "gone_at IS NULL AND (?3 IS NULL OR task = ?3)",
                          (now, job, task)).rowcount
