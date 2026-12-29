"""What a stretch of a job has to play (`jobos.server.pieces`): which picture files, in which order,
and what of the stretch lies in none of them and why. And the request with which the page asks this.

The recordings here are rows of the records without a file, because nothing of a file is read. The
word of a gap is held against what the server answers to whoever asks for the picture of a moment in
it.
"""

import tempfile
import unittest
from unittest import mock

from jobos import ring
from jobos.server import deletion, meetings, pieces, timeline
from tests.test_server_app import OWNER, ListenerCase
from tests.test_server_timeline import T0, TimelineCase

P = ring.PERIOD
LATE = timeline.LATE_SECONDS


class Stretch(TimelineCase):
    """A laptop, whose recordings a test makes. Its times are counted from `T0`."""

    def file(self, start, ended=None, track=ring.VIDEO, client=None):
        """A file that begins at `start`. `ended` is when its recording ended, where the computer
        said so."""
        return self.index(client or self.one, track, T0 + start,
                          ended=None if ended is None else T0 + ended)

    def too_old(self, name, client=None):
        """The server deletes the file `name` for its age."""
        self.store.mark_pruned(self.store.segment((client or self.one).id, name))

    def delete(self, first, last):
        """A person has a stretch deleted."""
        made = deletion.Deletions(self.store, self.archive,
                                  meetings.Pass(self.store, self.archive), self.root,
                                  clock=lambda: T0 + 24 * 3600)
        asked = {"from": T0 + first, "to": T0 + last}
        # A deletion looks for pictures in the temporary directory, which here is the test's.
        with mock.patch.object(tempfile, "tempdir", str(self.root)):
            removed = made.by_owner("acme", {**asked, "dry": True})["removed"]
            made.by_owner("acme", {**asked, "within": removed})

    def found(self, first, last, *clients):
        """The pieces and the gaps of a stretch: the pairing, the start and the end of the ones, and
        the two edges and the word of the others."""
        found = pieces.found(self.store, "acme", [one.id for one in clients or [self.one]],
                             T0 + first, T0 + last)
        self.assertEqual(sorted(found), ["gaps", "pieces"])
        return ([(row["client"], row["start"] - T0,
                  None if row["ended"] is None else row["ended"] - T0)
                 for row in found["pieces"]],
                [(gap["from"] - T0, gap["to"] - T0, gap["why"]) for gap in found["gaps"]])

    def gaps(self, first, last, *clients):
        return self.found(first, last, *clients)[1]


class Found(Stretch):
    def test_the_pieces_of_a_stretch_are_its_picture_files_in_order_and_the_gaps_say_why(self):
        self.store.leave(self.one.id)
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        other, _ = self.store.pair(self.store.invite("acme"), "studio", "linux")
        # Before the stretch, over its first edge, and up to a break.
        self.file(-P, -1)
        self.file(2, P + 1)
        self.file(P + 1, 2 * P)
        # After the break two files begin in one second: the last one of the pairing before, which
        # the next one sent, and the first one of that.
        self.file(4 * P, 4 * P + 250, client=again)
        self.file(4 * P, 4 * P + 100)
        # Nobody said when this recording ended.
        self.file(5 * P, client=again)
        # Sound alone, then sound with pictures that were deleted for their age.
        self.file(6 * P, 7 * P, ring.AUDIO, again)
        self.file(7 * P, 8 * P + 1, ring.AUDIO, again)
        self.too_old(self.file(8 * P, 9 * P, client=again), again)
        self.file(8 * P, 9 * P, ring.AUDIO, again)
        # Over the last edge, and behind it.
        self.file(9 * P, 10 * P + 3, client=again)
        self.file(10 * P + 3, 11 * P, client=again)
        # What another computer recorded meanwhile fills no gap of this one.
        self.file(2 * P, 3 * P, client=other)

        self.assertEqual(self.found(30, 9 * P + 60, self.one, again), (
            [(self.one.id, 2, P + 1), (self.one.id, P + 1, 2 * P),
             (self.one.id, 4 * P, 4 * P + 100), (again.id, 4 * P, 4 * P + 250),
             (again.id, 5 * P, None), (again.id, 9 * P, 10 * P + 3)],
            [(2 * P, 4 * P, "nothing"), (4 * P + 250, 5 * P, "nothing"),
             (6 * P, 8 * P, "sound"), (8 * P, 9 * P, "not_kept")]))

    def test_a_file_holds_a_moment_up_to_its_end_and_an_unknown_end_is_a_little_after_the_period(
            self):
        """The rule of a deletion (`ring.may_hold`), so that what is watched is what one removes.
        The gap behind such a file begins with the end of its period, where the bar ends it too."""
        self.file(10, 100)
        self.file(P + 5)
        first, unknown = ((self.one.id, 10, 100), (self.one.id, P + 5, None))
        for edges, held in (((0, 10), []), ((0, 11), [first]), ((100, P), [first]),
                            ((101, P), []), ((2 * P + LATE, 3 * P), [unknown]),
                            ((2 * P + LATE + 1, 3 * P), [])):
            with self.subTest(stretch=edges):
                self.assertEqual(self.found(*edges)[0], held)
        self.assertEqual(self.gaps(P, 3 * P), [(2 * P, 3 * P, "nothing")])
        self.assertEqual([(found["start"] - T0, found["end"] - T0)
                          for found in timeline.stretches(self.store, "acme")],
                         [(10, 100), (P + 5, 2 * P)])

    def test_files_of_one_second_are_in_the_order_of_their_ends_and_then_of_their_pairings(self):
        """Where both are the same any order would do, as long as it is always the same."""
        pairings = sorted([self.one, *(self.store.pair(self.store.invite("acme"), "laptop",
                                                       "linux")[0] for _ in range(5))],
                          key=lambda client: client.id)
        for number, client in enumerate(pairings):
            self.file(0, 200 - number, client=client)
            self.file(P, P + 200, client=client)
        self.assertEqual([(one, begins) for one, begins, _ in self.found(0, 2 * P, *pairings)[0]],
                         [*((client.id, 0) for client in reversed(pairings)),
                          *((client.id, P) for client in pairings)])

    def test_a_file_of_an_unknown_end_counts_as_the_one_that_ended_last(self):
        """It can reach further than any end that a computer said."""
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        for one, ended in ((self.one, None), (again, P + LATE)):
            self.file(0, ended, client=one)
        self.assertEqual([one for one, _, _ in self.found(0, P, self.one, again)[0]],
                         [again.id, self.one.id])

    def test_what_is_as_short_as_the_change_from_one_file_to_the_next_is_no_gap(self):
        """At the two edges and in between, and whether there is sound or not."""
        self.file(LATE, 100)
        self.file(100 + LATE, 200)
        self.file(100, 100 + LATE, ring.AUDIO)
        self.assertEqual(self.gaps(0, 200 + LATE), [])
        self.assertEqual(self.gaps(-1, 201 + LATE),
                         [(-1, LATE, "nothing"), (200, 201 + LATE, "nothing")])

    def test_a_gap_begins_where_the_last_of_the_files_before_it_ended(self):
        """Also behind a file that began later and ended earlier, as one of another pairing can."""
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        self.file(0, P)
        self.file(100, 150, client=again)
        self.assertEqual(self.gaps(0, 2 * P, self.one, again), [(P, 2 * P, "nothing")])

    def test_a_break_of_one_reason_is_one_gap_whatever_its_files_are(self):
        """The sound begins a moment after the last picture, and its files follow one another with
        the seconds between them that a recorder takes for the next one."""
        self.file(0, P)
        self.file(P + 3, 2 * P, ring.AUDIO)
        self.file(2 * P + 5, 3 * P, ring.AUDIO)
        self.file(3 * P + 4, 3 * P + 12, ring.AUDIO)
        self.file(3 * P + 12, 4 * P, ring.AUDIO)
        self.assertEqual(self.gaps(0, 6 * P), [(P, 4 * P, "sound"), (4 * P, 6 * P, "nothing")])

    def test_a_little_sound_within_a_break_makes_no_gap_of_its_own(self):
        self.file(P, P + LATE, ring.AUDIO)
        self.assertEqual(self.gaps(0, 2 * P), [(0, 2 * P, "nothing")])
        self.file(P, P + LATE + 1, ring.AUDIO)
        self.assertEqual(self.gaps(0, 2 * P), [
            (0, P, "nothing"), (P, P + LATE + 1, "sound"), (P + LATE + 1, 2 * P, "nothing")])


class Held(Stretch):
    """The two questions that a file of a stretch needs beside its pieces."""

    def test_the_gaps_go_by_what_is_held_and_not_by_what_the_records_have(self):
        """A file can end before its computer said, or hold nothing at all."""
        self.file(0, P)
        self.file(P, 2 * P)
        self.file(P, 2 * P, ring.AUDIO)
        for held, gaps in (([], [(0, P, "nothing"), (P, 2 * P, "sound")]),
                           ([(0, P)], [(P, 2 * P, "sound")]),
                           ([(0, P - LATE), (P, 2 * P + 60)], []),
                           ([(0, P - LATE - 1), (P, 2 * P)], [(P - LATE - 1, P, "nothing")])):
            with self.subTest(held=held):
                found = pieces.missing(self.store, "acme", [self.one.id], T0, T0 + 2 * P,
                                       iter([(T0 + first, T0 + last) for first, last in held]))
                self.assertEqual([(gap["from"] - T0, gap["to"] - T0, gap["why"])
                                  for gap in found], gaps)

    def test_two_pairings_of_a_name_that_recorded_at_once_are_two_computers(self):
        """The rule of the page's bars: longer than the files of one recorder can overlap, whichever
        of the two is named first, and never between two names or within one pairing."""
        stands = {"one": "again", "again": "again", "other": "other"}

        def apart(*stretches):
            return pieces.apart([{"client": client, "start": start, "end": end}
                                 for client, start, end in stretches], stands)

        self.assertEqual(apart(("one", 0, 100), ("again", 100 - LATE, 200)), set())
        for late in (("one", 0, 100), ("again", 99 - LATE, 200)), (
                ("again", 0, 100), ("one", 0, 200)):
            self.assertEqual(apart(*late), {"again"})
            self.assertEqual(apart(*reversed(late)), {"again"})
        self.assertEqual(apart(("one", 0, 100), ("other", 0, 100), ("one", 0, 50)), set())
        self.assertEqual(apart(), set())


class Why(Stretch):
    """The word of a gap, and what `frame` answers for a moment in it."""

    def said(self, at, *clients):
        """The error for the picture of a moment, or None where there is one."""
        try:
            with mock.patch.object(timeline, "cut_frame", return_value=b"a picture"):
                timeline.frame(self.store, self.archive, "acme", T0 + at,
                               [one.id for one in clients or [self.one]])
        except timeline.TimelineError as error:
            return error.code, ("by a person" if "person's word" in str(error) else
                                "for its age" if "no longer kept" in str(error) else None)

    def test_a_gap_has_the_reason_that_the_picture_of_its_moments_has(self):
        """What a person had deleted is told apart from what was deleted for its age.

        A deletion removes whole files, so what a computer lost can begin before the stretch that
        was asked for. A file from there that arrives afterward is taken. Where two reasons are true
        of a moment for that, the gap has the one that the picture has."""
        for number in range(6):
            self.file(number * P, (number + 1) * P)
            self.file(number * P, (number + 1) * P, ring.AUDIO)
        self.file(6 * P, 7 * P, ring.AUDIO)
        self.too_old(ring.segment_name("v", T0 + P))
        self.delete(4 * P - 10, 5 * P - 10)
        self.file(3 * P + 50, 3 * P + 150, ring.AUDIO)
        self.too_old(self.file(3 * P + 160, 3 * P + 260))
        found, gaps = self.found(0, 8 * P)
        self.assertEqual([begins for _, begins, _ in found], [0, 2 * P, 5 * P])
        self.assertEqual(gaps, [
            (P, 2 * P, "not_kept"), (3 * P, 3 * P + 160, "deleted"),
            (3 * P + 160, 3 * P + 260, "not_kept"), (3 * P + 260, 5 * P, "deleted"),
            (6 * P, 7 * P, "sound"), (7 * P, 8 * P, "nothing")])
        errors = {"nothing": ("no_picture", None), "sound": ("no_picture", None),
                  "not_kept": ("not_kept", "for its age"), "deleted": ("not_kept", "by a person")}
        self.assertEqual(sorted(errors), sorted(pieces.WHY))
        for first, last, why in gaps:
            for at in (first + LATE + 1, (first + last) // 2, last - LATE - 1):
                with self.subTest(why=why, at=at):
                    self.assertEqual(self.said(at), errors[why])
        for _, begins, ended in found:
            self.assertIsNone(self.said((begins + ended) // 2))

    def test_a_deletion_of_one_pairing_is_said_of_every_pairing_of_the_computer(self):
        """As `frame` says it, which goes by the computer. That of another one is none of its."""
        self.file(0, P)
        self.delete(10, 20)
        self.store.leave(self.one.id)
        again, _ = self.store.pair(self.store.invite("acme"), "laptop", "linux")
        other, _ = self.store.pair(self.store.invite("acme"), "studio", "linux")
        for client, why, error in ((self.one, "deleted", ("not_kept", "by a person")),
                                   (again, "deleted", ("not_kept", "by a person")),
                                   (other, "nothing", ("no_picture", None))):
            with self.subTest(client=client):
                self.assertEqual(self.gaps(0, P, client), [(0, P, why)])
                self.assertEqual(self.said(100, client), error)


class Request(ListenerCase):
    """`GET /v1/owner/jobs/<job>/pieces`, from a real listener."""

    def setUp(self):
        super().setUp()
        self.client, _ = self.paired()
        for start, ended in ((T0, T0 + P + 2), (T0 + 4 * P, None)):
            self.store.record_segment(self.client, "acme", ring.segment_name("v", start), "v",
                                      start, 100, "0" * 64, ended=ended)

    def get(self, query, kind="pieces", job="acme", token=OWNER):
        return self.ask("GET", f"/v1/owner/jobs/{job}/{kind}?{query}", token=token)

    def test_the_answer_has_the_pairing_and_the_two_ends_of_each_file_and_the_gaps(self):
        """And nothing else of what the records have of a file. The page is given it with a key that
        only reads."""
        other, _ = self.paired(name="studio")
        access = self.service.page
        query = f"start={T0 + 60}&end={T0 + 5 * P}&client={other}&client={self.client}"
        for token in (OWNER, access.exchange(access.ticket(read_only=True))):
            self.assertEqual(self.get(query, token=token), (200, {
                "pieces": [{"client": self.client, "start": T0, "end": T0 + P + 2},
                           {"client": self.client, "start": T0 + 4 * P, "end": None}],
                "gaps": [{"from": T0 + P + 2, "to": T0 + 4 * P, "why": "nothing"}]}))

    def test_an_edge_is_refused_as_the_timeline_refuses_it(self):
        """Both are asked for, as for the sound of a range there."""
        for edges in (f"end={T0}", f"start={T0}", "", f"start=&end={T0}", f"start=noon&end={T0}",
                      f"start={T0}&end={T0}.5"):
            with self.subTest(query=edges):
                refused = self.get(f"{edges}&client={self.client}")
                status, answer = self.get(f"{edges}&sound=1", "timeline")
                self.assertEqual((refused[0], refused[1]["error"]), (400, "bad_query"))
                self.assertEqual((status, answer["error"]), (400, "bad_query"))
                if "whole number" in answer["message"]:
                    self.assertEqual(refused[1], answer)

    def test_a_pairing_that_the_job_has_not_is_refused_as_for_a_picture(self):
        """One that is named beside a pairing of the job is passed over, as it is there."""
        self.store.add_job("globex")
        elsewhere, _ = self.paired("globex")
        edges = f"start={T0}&end={T0 + 60}"
        with mock.patch.object(timeline, "cut_frame", return_value=b""):
            for client in ("c_unknown", elsewhere):
                with self.subTest(client=client):
                    for kind, asked in (("pieces", edges), ("frame", f"at={T0}")):
                        status, answer = self.get(f"{asked}&client={client}", kind)
                        self.assertEqual((status, answer["error"]), (404, "no_picture"), kind)
        status, answer = self.get(f"{edges}&client=c_unknown&client={self.client}")
        self.assertEqual((status, len(answer["pieces"])), (200, 1))

    def test_a_request_without_a_pairing_or_for_no_job_is_refused_and_no_other_is_answered(self):
        edges = f"start={T0}&end={T0 + 60}"
        status, answer = self.get(edges)
        self.assertEqual((status, answer["error"]), (400, "bad_query"))
        self.assertIn("client", answer["message"])
        status, answer = self.get(f"{edges}&client={self.client}", job="nowhere")
        self.assertEqual((status, answer["error"]), (404, "no_job"))
        path = f"/v1/owner/jobs/acme/pieces?{edges}&client={self.client}"
        for method, asked in (("POST", path), ("GET", path.replace("pieces", "pieces/one"))):
            status, answer = self.ask(method, asked, {} if method == "POST" else None, OWNER)
            self.assertEqual((status, answer["error"]), (404, "not_found"), method)


if __name__ == "__main__":
    unittest.main()
