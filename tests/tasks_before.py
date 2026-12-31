"""For a test that makes a file of an earlier form out of the records of today: the statements that
take out what the step with the states of a task brought, and the table of a later step that refers
to the tasks. The step makes the four tables anew, as they were before it, and adds its columns to
them. Another statement takes out the column that a later step added to what was measured of the
sound."""

from jobos.server import store

STEP = next(number for number, statements in store._STEPS.items()
            if any("ADD COLUMN follow" in statement for statement in statements))
"""The number of the step, found by what it brings."""

TABLES = ("DROP TABLE draft_sources", "DROP TABLE drafts", "DROP TABLE tasks",
          "DROP TABLE messages", "DROP TABLE conversations")

ALL = (*TABLES, "DROP TRIGGER deletions_name_replies",
       "ALTER TABLE deletions DROP COLUMN replies")
"""With the column of the deletions, for a file that keeps their table."""

SOUND_STEP = next(number for number, statements in store._STEPS.items()
                  if any("ADD COLUMN loud" in statement for statement in statements))
SOUND = "ALTER TABLE sound DROP COLUMN loud"
"""For a file of a form before `SOUND_STEP`."""
