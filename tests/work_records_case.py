"""What the tests of the names of a day's work share (`jobos.server.work`): pieces of work that are
written into the records as they stand there, whoever may write them, and two jobs that have them.

A time is written as text, and its second moment is the one after the last minute. In `Case` it is a
pair of minutes after `T0`, as `10 25`, with the name of the computer behind it where that is not
the first one. In `Tuesday` it is one of the day of `tests.work_case`, as `09:02 10:25`, or of so
many days before it, of which there is no recording, as `-1 13:20 15:00`."""

import json

from jobos import ring
from jobos.server import clock
from tests import care_records_case, work_case
from tests.care_records_case import P, T0


def at(minute: float) -> int:
    """The moment that lies so many minutes after `T0`."""
    return int(T0 + 60 * minute)


class Names:
    """For a test case that has `store`, `now` and `times`, which gives such texts as the records
    name a time, `[[client, from, to], ...]`."""

    def timed(self, piece: int | None, *spans: str, job: str = "acme", writer: str = "pass",
              was: int | None = None) -> None:
        """Rows of time that belong to a piece of work, or with None to no piece."""
        with self.store.transaction() as db:
            db.executemany("INSERT INTO work_times VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           [(job, first, last, client, piece, writer, was, self.now)
                            for client, first, last in self.times(*spans)])

    def piece(self, title: str, *spans: str, job: str = "acme", writer: str = "pass",
              rests: list[str] | None = None, **columns) -> int:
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

    def sentence(self, piece: int, text: str, *spans: str, writer: str = "pass") -> None:
        """A sentence of a piece that rests on these times and tells from the first of them on."""
        times = self.times(*spans)
        with self.store.transaction() as db:
            db.execute("INSERT INTO work_sentences VALUES (?, ?, ?, ?, ?, ?)",
                       (piece, times[0][1], json.dumps(times), text, writer, self.now))

    def join(self, piece: int, into: int | None, writer: str = "person") -> None:
        with self.store.transaction() as db:
            db.execute("UPDATE work SET part_of = ?, joined = ? WHERE id = ?",
                       (into, writer, piece))

    # What the records hold

    def held(self, table: str) -> list[dict]:
        return [dict(row) for row in self.store._all(f"SELECT * FROM {table} ORDER BY rowid")]

    def titles(self) -> dict[int, str]:
        return {row["id"]: row["title"] for row in self.held("work")}

    def said(self) -> list[str]:
        """The texts of the sentences, in the order of the time of which they tell."""
        return [row["text"] for row in self.store._all(
            "SELECT text FROM work_sentences ORDER BY at, work")]


class Case(Names, care_records_case.Case):
    """A job whose clock is UTC, with one computer that has recorded nothing yet, `client`."""

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.by = clock.of(self.store, "acme")
        self.computers = {}
        self.client = self.computer("laptop")

    def computer(self, name: str, **more):
        """A computer that is paired with the job, for the times that name it."""
        self.computers[name] = self.paired(name, **more)
        return self.computers[name]

    def recorded(self, *spans: str, track: str = ring.VIDEO) -> None:
        """Have the server take the recordings of these times, one for each period. Each ends a
        second before the next one begins."""
        clients = {client.id: client for client in self.store.clients()}
        for client, first, last in self.times(*spans):
            for start in range(first, last, P):
                self.deliver(clients[client], start, min(start + P, last) - 1, track)

    def times(self, *spans: str) -> list[list]:
        found = []
        for span in spans:
            first, last, *name = span.split()
            client = self.computers[name[0]] if name else self.client
            found.append([client.id, at(float(first)), at(float(last))])
        return found

    def kept(self, job: str = "acme") -> list[tuple]:
        """The time that the records have, as `(from, to, piece)` in minutes after `T0`."""
        return [((row["start"] - T0) / 60, (row["until"] - T0) / 60, row["work"])
                for row in self.store._all(
                    "SELECT * FROM work_times WHERE job = ? ORDER BY start", (job,))]


class Tuesday(Names, work_case.Case):
    """The invented Tuesday, in the evening."""

    def times(self, *spans: str) -> list[list]:
        found = []
        for span in spans:
            *days, first, last = span.split()
            if days:
                apart = 86400 * int(days[0])
                found.append([self.desk.id, *(work_case.at(one) + apart for one in (first, last))])
            else:
                found += work_case.times(first, last, self.SECOND)
        return found

    def named(self) -> dict[str, int]:
        """Give the pieces of the day their names, their time and their sentences, as the daily pass
        does. The numbers of the pieces by their titles."""
        numbers = {}
        for title, sentence, spans in work_case.PIECES:
            numbers[title] = self.piece(title, *spans)
            self.sentence(numbers[title], sentence, *spans)
        return numbers

    def day(self, day=work_case.DAY, **more) -> dict:
        return self.store.work.day("acme", day, self.by, self.settings, self.now, **more)

    def one(self, of) -> dict:
        return self.store.work.piece("acme", str(of), self.by, self.settings, self.now)

    @staticmethod
    def spans(stretches: list) -> list[str]:
        """Stretches as `09:02 10:25 75`, with their gaps behind them, and what lies aside as `09:48
        09:56 not_recorded`."""
        def clocked(values: list) -> list[str]:
            return [work_case.shown(one) if type(one) is int else one for one in values]
        return [" ".join(clocked(one[:3])) if isinstance(one, list) else
                " ".join([*clocked([one["from"], one["to"]]), str(one["minutes"]),
                          *(word for gap in one["gaps"] for word in clocked(gap))])
                for one in stretches]
