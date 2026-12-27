"""Going on from the last place of an answer to the older ones (`jobos.server.text_search.search`):
all answers together are the whole list, each place once."""

import random
import unittest
from unittest import mock

from jobos import ring
from jobos.server.text_search import TextError
from tests.text_search_case import FAILED, T0, WAITS, Case


class Pages(Case):
    def pages(self, question: str, limit: int, between=None, **more) -> list[list[dict]]:
        """Every answer to a question, one after the other. `between` is called before each one but
        the first."""
        pages, after = [], None
        while not pages or after is not None:
            if pages and between is not None:
                between()
            answer = self.search(question, limit=limit, after=after, **more)
            pages.append(answer["places"])
            after = answer["next"]
            self.assertLess(len(pages), 500, "the answers come to no end")
        return pages


class GoingOn(Pages):
    def turns(self, places: int, client=None) -> None:
        """Pictures ten seconds apart that have the word and lack it in turn, twenty in each
        recording."""
        for first in range(0, 2 * places, 20):
            shown = [(10 * place, f"one {first + place}" if place % 2 else "other")
                     for place in range(min(20, 2 * places - first))]
            self.shown(T0 + 15 * first, *shown, ended=T0 + 15 * first + 300, client=client)

    def test_an_answer_has_twenty_places_where_the_question_does_not_say(self):
        self.turns(45)
        answer = self.search("one")
        self.assertEqual(len(answer["places"]), 20)
        [client, at] = answer["next"].split(":")
        self.assertEqual((client, int(at)),
                         (self.studio.id, round(1000 * answer["places"][-1]["from"])))

    def test_all_answers_together_are_the_whole_list(self):
        for places, lengths in ((20, [20]), (21, [20, 1]), (45, [20, 20, 5])):
            with self.subTest(places=places):
                self.studio = self.paired(f"studio {places}")
                self.turns(places)
                asked = {"clients": [self.studio.id]}
                pages = self.pages("one", 20, **asked)
                self.assertEqual([len(page) for page in pages], lengths)
                every = [place for page in pages for place in page]
                self.assertEqual(every, self.places("one", limit=100, **asked))
                self.assertEqual(len({place["at"] for place in every}), places)

    def test_two_computers_that_show_the_same_at_the_same_times(self):
        """Of two places that end at one moment that of the smaller identifier comes first, also
        where an answer ends between the two."""
        self.studio = self.paired("studio", identifier="c_bbbbbbbbbbbb")
        self.now += 1
        laptop = self.paired("laptop", identifier="c_aaaaaaaaaaaa")
        for client in (self.studio, laptop):
            self.turns(23, client)
        for limit in (1, 7, 20):
            with self.subTest(limit=limit):
                every = [place for page in self.pages("one", limit) for place in page]
                self.assertEqual(len(every), 46)
                both = sorted([self.studio.id, laptop.id])
                for one, other in zip(every[::2], every[1::2]):
                    self.assertEqual([one["client"], other["client"]], both)
                    self.assertEqual({**one, "client": None}, {**other, "client": None})
                ends = [place["to"] for place in every[::2]]
                self.assertEqual(ends, sorted(set(ends), reverse=True))

    def test_a_computer_whose_places_are_all_given_is_not_begun_anew(self):
        """The word that goes on keeps what the answers before the last one gave."""
        laptop = self.paired("laptop")
        self.shown(T0, (0, "one a"), (10, "-"), (20, "one b"), (30, "-"), (40, "one c"),
                   ended=T0 + 50, client=laptop)
        self.shown(T0 + 100, (0, "one d"), (10, "-"), (20, "one e"), (30, "-"), (40, "one f"),
                   ended=T0 + 150)
        self.assertEqual([[place["title"] for place in page] for page in self.pages("one", 2)],
                         [["one f", "one e"], ["one d", "one c"], ["one b", "one a"]])

    def test_a_place_that_is_cut_by_the_stretch_is_given_once(self):
        """It begins where the stretch does, and nothing of its computer is older."""
        laptop = self.paired("laptop")
        for client in (self.studio, laptop):
            self.shown(T0, (0, "one"), (100, "-"), (200, "one"), ended=T0 + 300, client=client)
        pages = self.pages("one", 1, start=T0 + 50)
        self.assertEqual([(place["from"] - T0, place["to"] - T0) for [place] in pages],
                         [(200, 300), (200, 300), (50, 100), (50, 100)])

    def test_what_arrives_between_two_questions_changes_nothing_of_what_was_there(self):
        self.turns(45)
        whole = self.places("one", limit=100)
        starts = iter(range(T0 + 3000, T0 + 9000, 300))
        pages = self.pages("one", 7, between=lambda: self.shown(next(starts), (0, "one more")))
        self.assertEqual([place for page in pages for place in page], whole)
        self.assertGreater(len(self.places("one", limit=100)), len(whole))

    def test_a_word_of_another_form_is_refused(self):
        self.shown(T0, (0, "one"), ended=T0 + 60)
        for after in ("", "next", self.studio.id, f"{self.studio.id}:", ":1773496865204",
                      f"{self.studio.id}:1773496865204,", f",{self.studio.id}:1773496865204",
                      f"{self.studio.id}:-1773496865204", f"{self.studio.id}:1773496865.204",
                      f"{self.studio.id}:1773496865204\n", f"{self.studio.id}:1773496865204 ",
                      f"{self.studio.id}:1773496865204;c_1:5", f"{self.studio.id}:" + "9" * 16,
                      f"{self.studio.id.upper()}:1773496865204",
                      f"{self.studio.id}:\u0661\u0662\u0663", "x_1:1773496865204"):
            with self.subTest(after=ascii(after)), self.assertRaises(TextError) as refused:
                self.search("one", after=after)
            self.assertEqual(refused.exception.code, "bad_query")
        self.assertEqual(self.found("one", after=f"{self.studio.id}:" + "9" * 15), [(0, 60)])
        self.assertEqual(self.found("one", after="c_000000000000:5"), [(0, 60)],
                         "a pairing that is not there is no other form")


class AgainstTheRule(Pages):
    """The places of recordings that are made by chance, held against the rule as it is worked out
    here: from the first picture on, with every recording at hand."""

    def chance(self, rng: random.Random) -> list[dict]:
        """The recordings of a computer, with their moments in thousandths of a second. Most follow
        each other as those of a recorder do, and some overlap by any amount."""
        start, made = T0 + rng.randrange(400), []
        for _ in range(rng.randint(1, 8)):
            lasts = rng.choice((2, 9, 40, 200, 299, 306))
            begins = [0, *sorted(rng.sample(range(1, 1000 * lasts), rng.randint(0, 5)))]
            ends = [*begins[1:], 1000 * lasts + rng.choice((-400, 0, 900))]
            made.append({
                "start": start, "ended": rng.choice((None, start + lasts, start + lasts)),
                "becomes": rng.choice(("read",) * 7 + ("unread", "given up")),
                "pictures": [(begin, rng.randint(begin, max(begin, end - 1)), end, rng.choice(
                    ("one two", "one two", "one two", "one", "two", [], FAILED, WAITS)))
                    for begin, end in zip(begins, ends)]})
            start += max(1, rng.choice((lasts, lasts, lasts, lasts, rng.randint(1, lasts)))
                         + rng.choice((-6, -4, -1, 0, 4, 10, 11, 40)))
        return made

    def write(self, client, recordings: list[dict]) -> None:
        for one in recordings:
            begun = self.recorded(one["start"], one["ended"], client)
            if one["becomes"] == "unread":
                continue
            pictures = {at: (since, until, what) for since, at, until, what in one["pictures"]}
            one["pictures"] = [(since, at, until, what)
                               for at, (since, until, what) in pictures.items()]
            self.texts.write(
                begun, "example 1.0", size=[1920, 1080],
                chosen=[[at, since, until, 2 if what == WAITS else 1]
                        for at, (since, until, what) in pictures.items()],
                read=[[at, None if what == FAILED else self.lines(what)]
                      for at, (_, _, what) in pictures.items() if what != WAITS])
            if one["becomes"] == "given up":
                # What still waited has failed then.
                self.give_up(begun)
                one["pictures"] = [(since, at, until, FAILED if what == WAITS else what)
                                   for since, at, until, what in one["pictures"]]

    @staticmethod
    def lines(what) -> list[dict]:
        return [{"text": what, "left": 0, "top": 0, "width": 90, "height": 18}] if what else []

    @staticmethod
    def by_the_rule(recordings: list[dict], gone: list, words: list[str], start: float,
                    end: float) -> list[tuple]:
        """From when to when each place is and the moment of its last picture, the oldest first."""
        def ends_it(one: dict) -> bool:
            """Whether a place ends at this recording: it is not read, was given up, or has one of
            the words on no picture. It is not read as long as a picture waits and none was read."""
            became = {str(what) for *_, what in one["pictures"]}
            return (one["becomes"] != "read" or WAITS in became <= {WAITS, FAILED}
                    or not all(any(word in said for said in became - {WAITS, FAILED})
                               for word in words))

        def goes_on(one: int, other: int) -> bool:
            """Whether a place goes on from the one recording to the other, by their numbers."""
            for number in range(min(one, other), max(one, other)):
                before, after = recordings[number], recordings[number + 1]
                ended = (ring.period_end(before["start"]) if before["ended"] is None
                         else before["ended"])
                if ends_it(before) or ends_it(after) or after["start"] - ended > 10:
                    return False
                for second in range(ended, after["start"]):
                    if any(first <= second < last for first, last in gone):
                        return False
            return True

        # A recording counts up to where the next one begins, whatever becomes of either.
        begins = [*(1000 * one["start"] for one in recordings[1:]), float("inf")]
        pictures = [(1000 * one["start"] + since, 1000 * one["start"] + at, number,
                     min(1000 * one["start"] + until, begins[number]), what)
                    for number, one in enumerate(recordings) if one["becomes"] != "unread"
                    for since, at, until, what in sorted(one["pictures"], key=lambda one: one[0])]
        places, last = [], None
        for since, at, number, until, what in pictures:
            if since >= until or until <= 1000 * start or since >= 1000 * end or what == WAITS:
                continue
            if what == FAILED or not all(word in what for word in words):
                last = None
                continue
            if last is None or not goes_on(last, number):
                places.append([since, None, None])
            places[-1][1:] = until, at
            last = number
        return [(max(start, since / 1000), min(end, until / 1000), at / 1000)
                for since, until, at in places]

    def test_every_place_is_given_once_and_as_the_rule_has_it(self):
        rng, places, answers = random.Random(20260314), 0, 0
        for number in range(150):
            computers = {self.paired(f"{name} {number}").id: self.chance(rng)
                         for name in ("studio", "laptop")}
            for client, recordings in computers.items():
                self.write(self.store.client(client), recordings)
            start, end = rng.choice(((None, None), (T0 + 200, None), (None, T0 + 500.5),
                                     (T0 + 100, T0 + 700), (T0 + 400.25, T0 + 401)))
            question = rng.choice(("one two", "one two", "one", "two", "three"))
            gone = {client: (first, first + rng.choice((1, 5, 60, 900)))
                    for client in computers for first in [T0 + rng.randrange(1500)]}
            expected = sorted(
                ((client, *place) for client, recordings in computers.items()
                 for place in self.by_the_rule(recordings, [gone[client]], question.split(),
                                               float("-inf") if start is None else start,
                                               float("inf") if end is None else end)),
                key=lambda place: (-place[2], place[0]))
            limit = rng.choice((1, 2, 3, 100))
            with self.subTest(number=number), \
                    mock.patch.object(self.store, "deletions", return_value=[{"removed": gone}]):
                pages = self.pages(question, limit, start=start, end=end, clients=list(computers))
                self.assertEqual([(place["client"], place["from"], place["to"], place["at"])
                                  for page in pages for place in page], expected)
                self.assertEqual([len(page) for page in pages[:-1]], [limit] * (len(pages) - 1))
                self.assertTrue(pages[-1] or len(pages) == 1, "no answer leads to an empty one")
            places, answers = places + len(expected), answers + len(pages)
        self.assertGreater(places, 300)
        self.assertGreater(answers, 200)


if __name__ == "__main__":
    unittest.main()
