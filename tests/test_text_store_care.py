"""The words that were read from a recording are tied to that recording: they go with a stretch that
a person has deleted and with a delivery of other bytes, and they stay where the same bytes come
again and where only the video's file goes for its age."""

import unittest

from jobos import ring
from jobos.server import retention
from tests.care_records_case import P, T0, Case, content

ENGINE = "example 1.0"
DAY = 86400


class Words(Case):
    def setUp(self):
        super().setUp()
        self.client = self.paired()
        self.texts = self.store.screen_text

    def read(self, client, name: str, word: str) -> None:
        """Have the first picture of a recording read, in which `word` stood, while another one
        waits for the second go."""
        line = {"text": word, "left": 10, "top": 10, "width": 90, "height": 20}
        self.assertTrue(self.texts.write(
            self.store.segment(client.id, name), ENGINE, size=[1920, 1080],
            chosen=[[0, 0, 5000, 1], [5000, 5000, 60000, 2]], read=[[0, [line]]]))

    def rows(self, client) -> dict[str, tuple]:
        """The rows of a pairing as the file has them, by the names of the recordings."""
        return {row["name"]: tuple(row) for row in self.store._connection.execute(
            "SELECT * FROM screen_text WHERE client = ? ORDER BY name", (client.id,))}

    def found(self, client, word: str) -> list[str]:
        """The recordings in which a search finds the word."""
        return [one["name"] for one in self.texts.window(client.id, [word]) if one["has"]]


class Deleting(Words):
    def test_the_words_of_a_deleted_stretch_go_and_those_beside_it_stay(self):
        other = self.paired("tower")
        names = {client.id: [self.deliver(client, T0 + number * P, T0 + number * P + P - 1)
                             for number in range(4)] for client in (self.client, other)}
        for client in (self.client, other):
            for name in names[client.id]:
                self.read(client, name, "pallets")
        before = {client.id: self.rows(client) for client in (self.client, other)}
        self.assertEqual(self.delete(T0 + P + 10, T0 + 2 * P + 10, clients=[self.client.id])
                         ["unfinished"], 0)
        first, *_, last = names[self.client.id]
        self.assertEqual(self.rows(self.client),
                         {name: before[self.client.id][name] for name in (first, last)})
        self.assertEqual(self.found(self.client, "pallets"), [last, first])
        self.assertIsNone(self.texts.recording(self.client.id, names[self.client.id][1]))
        self.assertIsNone(self.texts.source("acme", T0 + P, [self.client.id]))
        self.assertEqual(self.rows(other), before[other.id])

    def test_a_word_that_went_with_its_stretch_is_in_no_file_of_the_records(self):
        self.read(self.client, self.deliver(self.client, T0, T0 + 299), "hunter2-hunter2")
        self.delete(T0 + 10, T0 + 20)
        for path in self.data.glob("server.db*"):
            self.assertNotIn(b"hunter2", path.read_bytes(), path.name)

    def test_a_delivery_that_a_deletion_turns_away_leaves_the_words_of_the_one_before_it(self):
        """What came first had ended before the stretch, and stays. Then the computer says that
        the recording reaches into it."""
        name = self.deliver(self.client, T0, T0 + 60)
        self.read(self.client, name, "pallets")
        self.delete(T0 + 100, T0 + 200)
        before = self.rows(self.client)
        self.assertEqual(self.found(self.client, "pallets"), [name])
        self.assertFalse(self.store.record_segment(self.client.id, "acme", name, ring.VIDEO, T0,
                                                   100, "b" * 64, T0 + 150))
        self.assertEqual(self.rows(self.client), before)


class DeliveredAgain(Words):
    def test_five_minutes_that_come_again_as_one_minute_lose_their_words_at_once(self):
        name = self.deliver(self.client, T0, T0 + 299)
        beside = self.deliver(self.client, T0 + P, T0 + P + 299)
        for one in (name, beside):
            self.read(self.client, one, "pallets")
        self.assertEqual(self.request(self.client, name, content("shorter"), T0 + 59)[0], 201)
        self.assertEqual(list(self.rows(self.client)), [beside])
        self.assertEqual(self.found(self.client, "pallets"), [beside])
        due = self.texts.due(1, 7)
        self.assertEqual((due["name"], due["ended"], due["chosen"]), (name, T0 + 59, None),
                         "it is read anew")

    def test_the_same_bytes_leave_the_words_as_they_are(self):
        name = self.deliver(self.client, T0, T0 + 299)
        self.read(self.client, name, "pallets")
        before = self.rows(self.client)
        self.assertEqual(self.request(self.client, name, content(name), T0 + 299)[0], 200)
        self.assertEqual(self.rows(self.client), before)
        # Where the file is gone, the server takes the same bytes once more and notes them anew.
        self.archive.remove("acme", self.client.id, name)
        arrival = self.store.segment(self.client.id, name)["arrival"]
        self.assertEqual(self.request(self.client, name, content(name), T0 + 299)[0], 201)
        self.assertGreater(self.store.segment(self.client.id, name)["arrival"], arrival)
        self.assertEqual(self.rows(self.client), before)


class OldVideo(Words):
    def test_the_words_stay_when_the_video_goes_for_its_age(self):
        name = self.deliver(self.client, T0, T0 + 299)
        self.read(self.client, name, "pallets")
        before = self.rows(self.client)
        self.assertEqual(self.texts.due(2, 30)["name"], name)
        self.assertEqual(retention.prune(self.store, self.archive, 1, T0 + 2 * DAY)[0], 1)
        self.assertEqual(self.rows(self.client), before)
        self.assertEqual(self.found(self.client, "pallets"), [name])
        [one] = self.texts.recordings("acme")
        self.assertEqual((one["state"], one["pruned"]), ("in_part", True))
        self.assertIsNone(self.texts.due(2, 30), "what waits for the second go is never read")

    def test_the_end_of_a_pairing_takes_no_words_away(self):
        name = self.deliver(self.client, T0, T0 + 299)
        self.read(self.client, name, "pallets")
        self.store.leave(self.client.id)
        self.store.revoke(self.client.id)
        self.assertEqual(self.found(self.client, "pallets"), [name])


if __name__ == "__main__":
    unittest.main()
