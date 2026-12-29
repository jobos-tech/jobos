"""What the tests of the names of a day's work share (`jobos.server.work`): a job with a computer, and
pieces of work that are written into the records as they stand there, whoever may write them."""

import json

from jobos.server import clock
from tests import care_records_case
from tests.care_records_case import T0


def at(minute: float) -> int:
    """The moment that lies so many minutes after `T0`."""
    return int(T0 + 60 * minute)


class Case(care_records_case.Case):
    """A time is given as a pair of minutes after `T0`, the first one and the one after the last. A
    third value names the computer that spoke for it, where that is not `self.client`."""

    def setUp(self):
        super().setUp()
        self.by = clock.by_zone("acme", "UTC")
        self.client = self.paired()

    def times(self, *spans) -> list[list]:
        """These times as the records name them."""
        return [[(client[0] if client else self.client).id, at(first), at(last)]
                for first, last, *client in spans]

    def timed(self, piece: int | None, *spans, job: str = "acme", writer: str = "pass",
              was: int | None = None) -> None:
        """Rows of time that belong to a piece of work, or with None to no piece."""
        with self.store.transaction() as db:
            db.executemany("INSERT INTO work_times VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           [(job, first, last, client, piece, writer, was, self.now)
                            for client, first, last in self.times(*spans)])

    def piece(self, title: str, *spans, job: str = "acme", writer: str = "pass",
              rests: list | None = None, **columns) -> int:
        """A piece of work with its title and its time, and its number. The title was given for all
        of that time, or for `rests`. `columns` are further ones of its row."""
        row = {"job": job, "title": title, "writer": writer, "made": self.now, "changed": self.now,
               "rests": json.dumps(self.times(*(spans if rests is None else rests))), **columns}
        with self.store.transaction() as db:
            number = db.execute(f"INSERT INTO work ({', '.join(row)}) "
                                f"VALUES ({', '.join('?' * len(row))})",
                                list(row.values())).lastrowid
        self.timed(number, *spans, job=job, writer=writer)
        return number

    def sentence(self, piece: int, text: str, *spans, writer: str = "pass") -> None:
        """A sentence of a piece that rests on these times and tells from the first of them on."""
        with self.store.transaction() as db:
            db.execute("INSERT INTO work_sentences VALUES (?, ?, ?, ?, ?, ?)",
                       (piece, at(spans[0][0]), json.dumps(self.times(*spans)), text, writer,
                        self.now))

    def join(self, piece: int, into: int | None, writer: str = "person") -> None:
        with self.store.transaction() as db:
            db.execute("UPDATE work SET part_of = ?, joined = ? WHERE id = ?",
                       (into, writer, piece))

    # What the records hold

    def held(self, table: str) -> list[dict]:
        return [dict(row) for row in self.store._all(f"SELECT * FROM {table} ORDER BY rowid")]

    def kept(self, job: str = "acme") -> list[tuple]:
        """The time that the records have, as `(from, to, piece)` in minutes after `T0`."""
        return [((row["start"] - T0) / 60, (row["until"] - T0) / 60, row["work"])
                for row in self.store._all(
                    "SELECT * FROM work_times WHERE job = ? ORDER BY start", (job,))]

    def titles(self) -> dict[int, str]:
        return {row["id"]: row["title"] for row in self.held("work")}

    def said(self) -> list[str]:
        """The texts of the sentences, in the order of the time of which they tell."""
        return [row["text"] for row in self.store._all(
            "SELECT text FROM work_sentences ORDER BY at, work")]
