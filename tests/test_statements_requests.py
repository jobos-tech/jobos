"""The owner's requests about the statements of a job (`jobos.server.statements_api`), asked of a
real listener: what each one answers, what it refuses, who may ask, and that the server's log gets
no word that somebody looked for."""

import json
import unittest
from unittest import mock
from urllib.parse import urlencode

from jobos.server import clock, statements
from tests import statements_case, test_text_api
from tests.statements_case import CREW, PILOT, SIGNS, T0

OWNER = "the owner's token"
JOB = "/v1/owner/jobs/acme"
STATEMENTS = f"{JOB}/statements"
DAY = 24 * 3600

RULES = ("The yard takes deliveries from six in the morning. No delivery is taken after four on "
         "Fridays. Whoever comes later waits at the gate until Monday.")
FRIDAYS = {"kind": "constraint", "text": "No delivery after 16:00 on Fridays.",
           "quote": "no delivery is taken after four on Fridays"}
"""The text of a document, and a statement that rests on it."""


class Asked(statements_case.Case):
    def setUp(self):
        super().setUp()
        self.listening()

    def get(self, path: str = "", address: str = STATEMENTS, **query) -> dict:
        """The answer to a question, which has to be one."""
        status, answer = self.ask("GET", f"{address}{path}?{urlencode(query, doseq=True)}", OWNER)
        self.assertEqual(status, 200, answer)
        return answer

    def refused(self, expected: tuple[int, str], path: str, method: str = "GET", body=None,
                token: str | None = OWNER, **more) -> str:
        """The sentence with which a request is refused, which has to be with this status and
        word."""
        status, answer = self.ask(method, path, token, body, **more)
        self.assertEqual((status, answer.get("error")), expected, (path, answer))
        self.assertEqual(set(answer), {"error", "message"})
        return answer["message"]

    def texts(self, **query) -> list[str]:
        return [one["text"] for one in self.get(**query)["statements"]]

    def numbers(self, **query) -> dict:
        """The numbers of a list that are not zero."""
        return {name: number for name, number in self.get(**query)["counts"].items() if number}

    # Statements

    def told(self, text: str, kind: str = "fact", day: str = "2026-03-12", person: bool = True,
             **more) -> dict:
        """A statement for a day, which the person writes, or without `person` an agent in a
        chat."""
        writer = {} if person else {"writer": "chat"}
        [answer] = self.write(person, day=day, statements=[{"kind": kind, "text": text, **more}],
                              **writer)
        return answer["written"]

    def ruled(self, text: str = RULES, given: dict = FRIDAYS, title: str = "Rules of the yard"):
        """A document, and a statement that an agent has made of it."""
        note = self.written("document", title, text=text)
        [answer] = self.write(writer="chat", document=note["id"], statements=[given],
                              wording=statements.wording_of(text))
        return note, answer["written"]


class TheList(Asked):
    def test_it_has_each_statement_as_it_is_and_what_the_memory_holds(self):
        meeting = self.met()
        pilot, signs, crew = self.stated(meeting, PILOT, SIGNS, CREW)
        _, fridays = self.ruled()
        self.told("The gate is painted green.")
        self.told("The yard has two cranes.", day="2026-03-11")
        gone = self.told("The yard has three cranes.", day="2026-03-10")
        self.now += 60
        self.store.statements.accept("acme", [crew["id"]], "page")
        self.store.statements.withdraw("acme", gone["id"], "page")
        answer = self.get()
        self.assertEqual(set(answer), {"statements", "more", "counts", "of", "reading"})
        self.assertEqual(answer["statements"], self.store.statements.every("acme"))
        self.assertEqual([one["text"] for one in answer["statements"]], [
            fridays["text"], crew["text"], signs["text"], pilot["text"],
            "The gate is painted green.", "The yard has two cranes."])
        self.assertEqual((answer["more"], answer["reading"]), (False, False))
        self.assertEqual(answer["counts"], {
            "decision": 1, "constraint": 1, "commitment": 0, "question": 1, "action": 1,
            "fact": 2, "unread": 3})
        self.assertEqual(answer["of"], {"statements": 6, "unread": 3, "withdrawn": 1,
                                        "meetings": 1, "documents": 1, "days": 2})

    def test_a_job_without_a_memory_has_an_answer_too(self):
        nothing = dict.fromkeys((*statements.KINDS, "unread"), 0)
        self.assertEqual(self.get(), {
            "statements": [], "more": False, "counts": nothing, "reading": False,
            "of": dict.fromkeys(("statements", "unread", "withdrawn", "meetings", "documents",
                                 "days"), 0)})
        self.store.job_settings.change("acme", {"read_meetings": True}, "page")
        self.assertIs(self.get()["reading"], True)

    def test_what_the_memory_holds_does_not_go_by_what_is_asked_for(self):
        """And counts a source once. What was withdrawn is a number of its own."""
        meeting = self.met()
        self.stated(meeting, PILOT, SIGNS)
        note, _ = self.ruled()
        self.ruled(RULES + " It is so.", title="More rules")
        [answer] = self.write(writer="chat", document=note["id"], wording=statements.wording_of(
            RULES), statements=[{**FRIDAYS, "text": "Fridays end at four.", "day": "2026-01-02"}])
        self.told("One of a day.")
        self.told("Two of a day.", person=False)
        _, gone = self.ruled(RULES + " It was so.", title="Old rules")
        for one in (gone, self.told("Withdrawn.", day="2026-03-01")):
            self.store.statements.withdraw("acme", one["id"], "page")
        for query in ({}, {"words": "nobody"}, {"kind": "fact", "limit": 1}, {"withdrawn": 1},
                      {"document": note["id"]}, {"before": f"{T0},{answer['written']['id']}"}):
            with self.subTest(query=query):
                self.assertEqual(self.get(**query)["of"], {
                    "statements": 7, "unread": 6, "withdrawn": 2, "meetings": 1, "documents": 2,
                    "days": 1})

    def test_a_meeting_is_one_whatever_it_was_called_and_also_when_it_is_gone(self):
        """Two computers that were in a meeting at one time have one each."""
        def held():
            return self.get()["of"]["meetings"]

        early, desk = self.met(T0 - DAY), self.met(client=self.paired("desk"))
        late = self.met(client=self.paired("tower"))
        self.stated(early, PILOT)
        self.stated(desk, PILOT, SIGNS)
        self.assertEqual(held(), 2)
        [one] = self.stated(late, PILOT)
        self.assertEqual(held(), 3)
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET meeting = 'another' WHERE id = ?", (one["id"],))
        self.stated(late, SIGNS)
        self.assertEqual(held(), 3, "one of them had another identifier when it was quoted first")
        last = self.met(T0 + DAY)
        self.store.statements.withdraw("acme", self.stated(last, CREW)[0]["id"], "page")
        self.assertEqual(held(), 3)
        self.stated(last, SIGNS)
        with self.store.transaction() as db:
            db.execute("DELETE FROM meetings WHERE id = ?", (last["id"],))
        self.assertEqual(held(), 4, "one that is gone is not the one before it")

    def test_what_is_asked_for_narrows_it(self):
        meeting, other = self.met(), self.met(T0 + DAY, client=self.paired("desk"))
        pilot, signs, crew = (one["text"] for one in self.stated(meeting, PILOT, SIGNS, CREW))
        self.stated(other, {**PILOT, "text": "The other pilot.", "whose": "Ada Byron"})
        note, fridays = self.ruled()
        green = self.told("The gate is green.", whose="Ada")["text"]
        for query, texts in (
                ({"kind": "decision"}, ["The other pilot.", pilot]),
                ({"kind": "commitment"}, []),
                ({"whose": "me"}, [crew]),
                ({"whose": " ada\u00a0 BYRON "}, ["The other pilot."]),
                ({"whose": "Ada"}, [green]),
                ({"whose": ""}, [fridays["text"], signs, pilot]),
                ({"standing": "accepted"}, [green]),
                ({"standing": "unread", "kind": "decision"}, ["The other pilot.", pilot]),
                ({"meeting": meeting["id"]}, [crew, signs, pilot]),
                ({"meeting": other["id"], "kind": "question"}, []),
                ({"document": note["id"]}, [fridays["text"]]),
                ({"document": "n_000000000000"}, []),
                ({"document": note["id"], "meeting": meeting["id"]}, []),
                ({"words": "pilot", "whose": "ada byron"}, ["The other pilot."]),
                ({"something": "else"}, ["The other pilot.", fridays["text"], crew, signs, pilot,
                                         green])):
            with self.subTest(query=query):
                self.assertEqual(self.texts(**query), texts)

    def test_since_goes_by_when_one_was_recorded_or_changed_and_not_by_when_it_holds_from(self):
        old, corrected = (self.told(text)["id"] for text in ("The old one.", "The changed one."))
        self.now += 100
        self.store.statements.correct("acme", corrected, {"kind": "decision"}, "page")
        self.now += 100
        self.told("The new one.", day="2020-01-01")
        for since, texts in ((self.now, ["The new one."]), (self.now - 99.5, ["The new one."]),
                             (self.now - 100, ["The changed one.", "The new one."]),
                             (f"{self.now - 200}.0", ["The changed one.", "The new one.",
                                                      "The old one."]),
                             (-5, ["The changed one.", "The new one.", "The old one."]),
                             (self.now + 1, [])):
            with self.subTest(since=since):
                self.assertEqual(sorted(self.texts(since=since)), texts)
        # A clock that was put back since says of a change that it was made before the writing.
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET changed = 0 WHERE id = ?", (old,))
        self.assertIn("The old one.", self.texts(since=self.now - 200))

    def test_a_meeting_is_looked_for_by_its_computer_and_its_time(self):
        """It can have another identifier by now, and be shorter or longer. One that the job does
        not have is said."""
        meeting = self.met()
        self.met(client=self.paired("desk"))
        self.stated(meeting, PILOT, SIGNS, CREW)
        listed = {one["text"]: one["at"] for one in self.get()["statements"]}
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET id = 'another', start = ?, \"end\" = ? WHERE id = ?",
                       (listed[SIGNS["text"]], listed[CREW["text"]], meeting["id"]))
        self.assertEqual(self.texts(meeting="another"), [SIGNS["text"]],
                         "from its first moment up to its end")
        said = self.refused((404, "no_meeting"), f"{STATEMENTS}?meeting={meeting['id']}")
        self.assertEqual(said, f"the job acme has no meeting {meeting['id']}")
        [desk] = [one["id"] for one in self.store.meetings("acme") if one["id"] != "another"]
        self.assertEqual(self.texts(meeting=desk), [], "the other computer said nothing")

    def test_one_that_was_withdrawn_is_in_it_only_where_it_is_asked_for(self):
        kept, gone = self.told("The kept one."), self.told("The withdrawn one.", person=False)
        self.store.statements.withdraw("acme", gone["id"], "page")
        self.assertEqual(self.texts(), [kept["text"]])
        self.assertEqual(self.numbers(), {"fact": 1})
        self.assertEqual(sorted(self.texts(withdrawn=1)), [kept["text"], gone["text"]])
        self.assertEqual(self.numbers(withdrawn=1), {"fact": 2, "unread": 1})

    def test_each_number_is_that_of_one_more_question(self):
        """So none of them goes by the kind, the standing, the place or the limit of this one."""
        meeting = self.met()
        self.stated(meeting, PILOT, SIGNS, CREW)
        self.told("The pilot has a flag.", whose="Ada")
        self.told("The pilot starts early.", kind="decision")
        every = {"decision": 2, "question": 1, "action": 1, "fact": 1, "unread": 3}
        last = self.get()["statements"][-1]
        for query in ({}, {"kind": "fact"}, {"standing": "unread"}, {"standing": "accepted"},
                      {"limit": 1}, {"before": f"{last['at']},{last['id']}"},
                      {"kind": "question", "standing": "accepted", "limit": 1}):
            with self.subTest(query=query):
                self.assertEqual(self.numbers(**query), every)
        for query, numbers in (
                ({"words": "pilot"}, {"decision": 2, "fact": 1, "unread": 1}),
                ({"whose": "ada"}, {"fact": 1}),
                ({"meeting": meeting["id"]}, {"decision": 1, "question": 1, "action": 1,
                                              "unread": 3}),
                ({"document": "n_000000000000"}, {}), ({"since": self.now + 1}, {})):
            with self.subTest(query=query):
                self.assertEqual(self.numbers(kind="fact", limit=1, **query), numbers)

    def test_one_of_a_kind_that_a_later_jobos_wrote_is_counted_under_its_word(self):
        """And is given with it, beside the others."""
        pilot, crew = self.stated(self.met(), PILOT, CREW)
        with self.store.transaction() as db:
            db.execute("UPDATE statements SET kind = 'risk' WHERE id = ?", (crew["id"],))
        crew = {**crew, "kind": "risk"}
        self.assertEqual(self.get()["statements"], [crew, pilot])
        for query in ({}, {"kind": "decision"}, {"limit": 1}):
            with self.subTest(query=query):
                self.assertEqual(self.numbers(**query), {"decision": 1, "risk": 1, "unread": 2})
        self.assertEqual(self.get(f"/{crew['id']}")["statement"], {**crew, "changes": []})

    def test_twenty_are_given_unless_it_asks_for_another_number(self):
        for first in range(0, 101, 20):
            self.write(True, day="2026-03-12", statements=[
                {"kind": "fact", "text": f"The number {number}."}
                for number in range(first, min(first + 20, 101))])
        for query, given, more in (({}, 20, True), ({"limit": 1}, 1, True),
                                   ({"limit": 100}, 100, True),
                                   ({"limit": 100, "words": "number 1"}, 20, False),
                                   ({"words": "number 1"}, 20, False),
                                   ({"limit": 19, "words": "number 1"}, 19, True)):
            with self.subTest(query=query):
                answer = self.get(**query)
                self.assertEqual((len(answer["statements"]), answer["more"]), (given, more))

    def test_a_list_goes_on_between_two_statements_of_one_moment(self):
        """Also where the last one that was given is there no more, and where the moment has a
        fraction or lies before 1970."""
        for text in ("one", "two", "three", "four", "five"):
            self.told(text)
        self.told("long ago", day="1960-02-01")
        meeting = self.met()
        self.stated(meeting, SIGNS, CREW)
        every = [one["id"] for one in self.get()["statements"]]
        self.assertEqual(len(every), 8)
        for remove in (False, True):
            found, before, more = [], {}, True
            while more:
                answer = self.get(limit=2, **before)
                found.append([one["id"] for one in answer["statements"]])
                last, more = answer["statements"][-1], answer["more"]
                before = {"before": f"{last['at']},{last['id']}"}
                if remove:
                    self.store.statements.remove("acme", last["id"])
            with self.subTest(remove=remove):
                self.assertEqual(found, [every[:2], every[2:4], every[4:6], every[6:]])

    def test_a_value_that_its_key_does_not_take_is_refused(self):
        kinds = "kind is one of decision, constraint, commitment, question, action, fact"
        standing = "standing is one of accepted, unread"
        since = "since is a moment in seconds since 1970"
        limit = "limit is a whole number from 1 to 100"
        before = "before is the at and the id of a statement, with a comma between them"
        there = "s_0123456789ab"
        for query, sentence in (
                ("kind=note", kinds), ("kind=", kinds), ("kind=unread", kinds),
                ("standing=read", standing), ("standing=", standing),
                ("since=soon", since), ("since=", since), ("since=nan", since),
                ("since=1_000", since), ("since=1e9", since), ("since=" + "9" * 400, since),
                ("limit=0", limit), ("limit=101", limit), ("limit=ten", limit), ("limit=", limit),
                ("limit=-1", limit), ("limit=1.0", limit), ("limit=%D9%A1", limit),
                ("limit=" + "9" * 5000, limit),
                ("before=", before), (f"before={T0}", before), (f"before={T0},", before),
                (f"before=,{there}", before), (f"before={T0},n_0123456789ab", before),
                (f"before={T0},{there},", before), (f"before=nan,{there}", before),
                (f"before={there},{T0}", before), (f"before={T0};{there}", before),
                ("withdrawn=0", "withdrawn is 1 or is left out"),
                ("withdrawn=", "withdrawn is 1 or is left out"),
                ("facts=yes", "facts is 1 or is left out")):
            with self.subTest(query=query[:40]):
                self.assertEqual(self.refused((400, "bad_query"), f"{STATEMENTS}?{query}"),
                                 sentence)
        for query in ("kind=fact&kind=none", f"before={T0},{there}", "limit=100", "words=",
                      "limit=007", f"since={T0}.25", "since=-1"):
            with self.subTest(query=query):
                self.assertEqual(self.ask("GET", f"{STATEMENTS}?{query}", OWNER)[0], 200)

    def test_what_a_removal_and_a_correction_change_is_in_the_next_answer(self):
        one = self.told("The gate is green.")
        self.now += 60
        self.store.statements.correct("acme", one["id"], {"text": "The gate is blue."}, "page")
        self.now += 60
        self.store.statements.correct("acme", one["id"], {"whose": "Ada"}, "page")
        self.now += 60
        self.store.statements.withdraw("acme", one["id"], "page")
        [given] = self.get(withdrawn=1)["statements"]
        self.assertEqual((given["text"], given["corrected"], given["changed"]),
                         ("The gate is blue.", self.now - 60, self.now),
                         "when it was corrected last, whatever was done with it since")
        self.store.statements.remove("acme", one["id"])
        self.assertEqual(self.get(withdrawn=1)["statements"], [])


class Words(Asked):
    def test_words_are_found_in_statements_and_in_facts_and_each_is_called_what_it_is(self):
        """A statement has them in its text, in its quote or in the name of whose it is, and all of
        them, wherever each stands. They are compared as the notes are."""
        meeting = self.met()
        self.stated(meeting, CREW, {**PILOT, "whose": "Ren\u00e9e"})
        green = self.told("The gate is green.")["text"]
        fact = self.written("fact", "Gates", text="The crew has two keys to the gate.")
        self.written("document", "Crew", text="The crew has no key to the gate.")
        for words, texts in (
                ("CREW", [CREW["text"]]), ("cre", [CREW["text"]]), ("friday ada", [CREW["text"]]),
                ("northern", []), ("twenty-third", [PILOT["text"]]),
                ("  rene\u0301e\tyards  ", [PILOT["text"]]), ("renee", []),
                ("gate crew", []), ("gate", [green]), ("nobody", [])):
            with self.subTest(words=words):
                self.assertEqual(self.texts(words=words), texts)
        self.assertEqual(self.texts(words=["crew", "ada"]), [CREW["text"]])
        self.assertEqual(self.texts(words=["crew", "gate"]), [], "each of them counts")
        answer = self.get(words="crew", facts=1)
        self.assertEqual([one["text"] for one in answer["statements"]], [CREW["text"]])
        self.assertEqual(answer["facts"], [{
            "id": fact["id"], "title": "Gates", "text": "The crew has two keys to the gate.",
            "characters": 34, "changed": fact["changed"]}])

    def test_words_do_not_run_over_from_one_place_into_the_next(self):
        self.stated(self.met(), {**PILOT, "text": "It ends so", "whose": "we"})
        self.assertEqual(self.texts(words="so"), ["It ends so"])
        for words in ("soSo", "thirdwe", "sowe"):
            self.assertEqual(self.texts(words=words), [])

    def test_the_facts_among_the_notes_are_given_where_they_are_asked_for(self):
        """With no kind or with that of a fact, whatever else narrows the statements."""
        self.told("The gate is green.")
        self.written("fact", "Gates", text="The crew has two keys.")
        for query, given in (({}, False), ({"kind": "fact"}, False), ({"facts": 1}, True),
                             ({"facts": 1, "kind": "fact"}, True),
                             ({"facts": 1, "kind": "decision"}, False),
                             ({"facts": 1, "standing": "unread", "limit": 1}, True)):
            with self.subTest(query=query):
                answer = self.get(**query)
                self.assertEqual("facts" in answer, given)
                self.assertEqual(len(answer.get("facts", ())), given)
        self.assertEqual(self.get(facts=1, words="nobody")["facts"], [])

    def test_twenty_facts_are_given_the_newest_change_first_each_with_its_first_2000_characters(
            self):
        long = "The crew\n  has " + "\U0001f511" * 1985 + " keys."
        for number in range(21):
            self.now += 1
            self.written("fact", f"Fact {number}", text=long if number == 20 else "Short.")
        facts = self.get(facts=1)["facts"]
        self.assertEqual([one["title"] for one in facts],
                         [f"Fact {number}" for number in range(20, 0, -1)])
        self.assertEqual((facts[0]["text"], facts[0]["characters"]), (long[:2000], len(long)))
        self.assertGreater(len(long), 2000)
        self.assertEqual(set(facts[0]), {"id", "title", "text", "characters", "changed"})


class OneStatement(Asked):
    def test_it_is_given_with_what_it_was_before(self):
        [one] = self.stated(self.met(), CREW)
        self.now += 60
        self.store.statements.correct("acme", one["id"], {"text": "Send it.", "whose": ""}, "page")
        self.store.statements.withdraw("acme", one["id"], "page")
        answer = self.get(f"/{one['id']}")
        self.assertEqual(answer, {"statement": self.store.statements.one("acme", one["id"])})
        self.assertEqual((answer["statement"]["corrected"], answer["statement"]["withdrawn"]),
                         (self.now, self.now), "one that was withdrawn is found by its identifier")
        self.assertEqual(answer["statement"]["changes"], [
            {"at": self.now, "what": "corrected", "kind": "action", "whose": "me",
             "text": CREW["text"]},
            {"at": self.now, "what": "withdrawn", "kind": "action", "whose": "",
             "text": "Send it."}])

    def test_one_that_the_job_does_not_have_is_said(self):
        for identifier in ("s_000000000000", "accept", "n_000000000000"):
            for path in ("", "/source"):
                said = self.refused((404, "no_statement"), f"{STATEMENTS}/{identifier}{path}")
                self.assertEqual(said, f"the job acme has no statement {identifier}")


class ThePassage(Asked):
    def passage(self, one: dict) -> dict:
        answer = self.get(f"/{one['id']}/source")
        self.assertEqual(set(answer), {"title", "text", "first", "last", "source_now"})
        return answer

    def test_the_passage_of_a_document_is_given_only_while_it_is_the_one_that_was_quoted(self):
        """300 characters on each side, cut where white space is, in a text with signs outside the
        first 65,536. What is counted are signs, and not the units in which a program keeps
        them."""
        key = "\U0001f511"
        before, after = f"{key * 9} " * 40, f" {key * 7}" * 50
        quote = f"No delivery{key} is taken\nafter four on Fridays"
        text = f"{before}{quote}.{after}"
        note, one = self.ruled(text)
        self.assertEqual(one["quote"], quote)
        answer = self.passage(one)
        self.assertEqual((answer["title"], answer["source_now"]), ("Rules of the yard", "same"))
        self.assertEqual(answer["text"], f"{before[-300:]}{quote}.{after[:296]}")
        self.assertEqual((answer["first"], answer["last"]), (300, 300 + len(quote)))
        self.assertEqual(answer["text"][answer["first"]:answer["last"]], quote)

        other = {"title": "New rules", "text": None, "first": None, "last": None}
        self.store.notes.write("acme", {"kind": "document", "id": note["id"], "title": "New rules",
                                        "text": text + " And more."})
        self.assertEqual(self.passage(one), {**other, "source_now": "changed"})
        self.store.notes.write("acme", {"kind": "document", "id": note["id"], "title": "New rules",
                                        "text": text})
        self.assertEqual(self.passage(one), {**answer, "title": "New rules"})
        self.store.notes.remove("acme", note["id"])
        self.assertEqual(self.passage(one), {**other, "title": None, "source_now": "gone"})
        self.assertEqual(self.get(f"/{one['id']}")["statement"]["quote"], quote)

    def test_it_begins_and_ends_with_a_whole_word_or_with_the_text(self):
        quote = "no delivery is taken after four on Fridays"
        for before, after, begins, ends in (
                ("", "", "", ""),
                ("In short, ", ".", "In short, ", "."),
                ("a" * 5 + " " + "b" * 299 + " ", " " + "c" * 299, "b" * 299 + " ",
                 " " + "c" * 299),
                ("a" * 5 + " " + "b" * 298 + " ", " " + "c" * 298 + " d", "b" * 298 + " ",
                 " " + "c" * 298),
                ("a" * 5 + " " + "b" * 300 + " ", " " + "c" * 299 + " d", "", " " + "c" * 299),
                ("one two\n" + "b" * 296 + "\u3000", "\n" + "c" * 296 + "\ttwo one", "b" * 296
                 + "\u3000", "\n" + "c" * 296),
                ("a" * 400 + "-", "-" + "c" * 400, "a" * 299 + "-", "-" + "c" * 299)):
            with self.subTest(before=before[:9], after=after[:9]):
                _, one = self.ruled(before + quote + after, {**FRIDAYS, "text": before[:9]
                                                             + after[:9] + "."})
                answer = self.passage(one)
                self.assertEqual(answer["text"], begins + quote + ends)
                self.assertEqual((answer["first"], answer["last"]),
                                 (len(begins), len(begins) + len(quote)))

    def test_the_document_is_looked_at_once(self):
        """Whatever becomes of it in the meantime, the passage is of the text that was held against
        the quote."""
        note, one = self.ruled()
        asked = self.store._one

        def changed(query, values=()):
            row = asked(query, values)
            if "FROM notes" in query:
                self.store.notes.write("acme", {"kind": "document", "id": note["id"],
                                                "title": "Other", "text": "Another text."})
            return row

        with mock.patch.object(self.store, "_one", changed):
            answer = self.passage(one)
        self.assertEqual((answer["title"], answer["text"], answer["source_now"]),
                         ("Rules of the yard", RULES, "same"))
        self.assertEqual(self.passage(one)["source_now"], "changed")

    def test_a_statement_from_another_source_has_none(self):
        [crew] = self.stated(self.met(), CREW)
        for one in (crew, self.told("The gate is green.")):
            said = self.refused((409, "other_kind"), f"{STATEMENTS}/{one['id']}/source")
            self.assertEqual(said, f"{one['id']} is from no document, and only the passage of a "
                                   "document is given here")


class TheMeetings(Asked):
    """What the list of a job's meetings, and one meeting, say of its statements."""

    def setUp(self):
        super().setUp()
        now, self.now = self.now, T0 - 3600
        self.store.job_settings.change("acme", {"read_meetings": True}, "page")
        self.now = now
        self.meeting = self.met()

    def recorded(self, meeting: dict) -> dict:
        return self.written("meeting", "The pilot", meeting=meeting["id"], input=meeting["sound"])

    def test_the_list_says_which_meetings_were_read_and_which_are_to_be(self):
        self.recorded(self.meeting)
        answer = self.get(address=f"{JOB}/meetings")
        self.assertEqual(set(answer), {"meetings", "reading"})
        self.assertIs(answer["reading"], True)
        [listed] = answer["meetings"]
        self.assertEqual((listed["statements"], listed["to_read"], listed["record"]),
                         ("none", True, "current"))
        self.assertEqual(self.get(f"/{self.meeting['id']}", f"{JOB}/meetings")["meeting"], listed)
        self.quoted(self.meeting, PILOT, writer="pass")
        [listed] = self.get(address=f"{JOB}/meetings")["meetings"]
        self.assertEqual((listed["statements"], listed["to_read"]), ("read", False))
        self.assertEqual(self.get(f"/{self.meeting['id']}", f"{JOB}/meetings")["meeting"], listed)

    def test_none_is_to_be_read_where_the_setting_is_off(self):
        self.recorded(self.meeting)
        self.store.job_settings.change("acme", {"read_meetings": False}, "page")
        answer = self.get(address=f"{JOB}/meetings")
        self.assertIs(answer["reading"], False)
        self.assertEqual([one["to_read"] for one in answer["meetings"]], [False])

    def test_a_meeting_that_may_still_be_going_on_is_none_to_be_read(self):
        """Whoever asks for such meetings too is told so of each of them, also where there is a
        transcript of what was said so far and a record of that."""
        self.recorded(self.meeting)
        [over] = self.get(address=f"{JOB}/meetings")["meetings"]
        self.assertIs(over["to_read"], True)
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET open = 1")
        self.assertEqual(self.get(address=f"{JOB}/meetings")["meetings"], [])
        [listed] = self.get(address=f"{JOB}/meetings", open=1)["meetings"]
        self.assertEqual((listed["so_far"], listed["record"], listed["wording"], listed["to_read"]),
                         (True, "current", over["wording"], False))
        for more in ({}, {"open": 1}):
            one = self.get(f"/{self.meeting['id']}", f"{JOB}/meetings", **more)["meeting"]
            self.assertIs(one["to_read"], False)


class ADocument(Asked):
    def test_it_is_given_with_the_wording_that_a_quote_from_it_names(self):
        note = self.written("document", "Rules of the yard", text=RULES + " \U0001f511")
        given = self.get(f"/{note['id']}", f"{JOB}/notes")["note"]
        self.assertEqual({**given, "wording": None}, {**note, "wording": None})
        self.assertRegex(given["wording"], "^[0-9a-f]{64}$")
        [answer] = self.write(writer="chat", document=note["id"], wording=given["wording"],
                              statements=[FRIDAYS])
        self.assertEqual(answer["written"]["source_now"], "same")

    def test_no_other_note_has_one_and_no_list_has_one(self):
        fact = self.written("fact", "Gates")
        self.written("document", "Rules of the yard", text=RULES)
        self.assertEqual(self.get(f"/{fact['id']}", f"{JOB}/notes"), {"note": fact})
        for note in self.get(address=f"{JOB}/notes")["notes"]:
            self.assertNotIn("wording", note)


class WhoMayAsk(Asked):
    def test_two_jobs_never_see_each_others_statements(self):
        """Also where both have a meeting of the same identifier and a statement of the same
        text."""
        self.store.add_job("globex")
        mine, _ = self.ruled()
        theirs = self.store.notes.write("globex", {"kind": "document", "title": "Rules",
                                                   "text": RULES})[0]
        self.store.notes.write("globex", {"kind": "fact", "title": "Theirs", "text": "A key."})
        [answer] = self.store.statements.write(
            "globex", {"writer": "chat", "document": theirs["id"], "statements": [FRIDAYS],
                       "wording": statements.wording_of(RULES)}, self.data, self.when)["answers"]
        one = answer["written"]
        self.now += 60
        self.store.statements.correct("globex", one["id"], {"whose": "Bryn"}, "page")
        [listed] = self.get(facts=1)["statements"]
        self.assertEqual((listed["document"], listed["corrected"]), (mine["id"], None))
        self.assertEqual(self.get(facts=1)["facts"], [])
        self.assertEqual(self.get()["of"]["statements"], 1)
        self.assertEqual(self.numbers(), {"constraint": 1, "unread": 1})
        self.assertEqual(self.texts(document=theirs["id"]), [])
        for path in ("", "/source"):
            self.refused((404, "no_statement"), f"{STATEMENTS}/{one['id']}{path}")
        found = self.get(address="/v1/owner/jobs/globex/statements")
        self.assertEqual([one["whose"] for one in found["statements"]], ["Bryn"])

    def test_a_job_that_is_not_there_is_said(self):
        for path in ("", "?words=one", "/s_000000000000", "/s_000000000000/source"):
            said = self.refused((404, "no_job"), f"/v1/owner/jobs/nowhere/statements{path}")
            self.assertEqual(said, "there is no job called nowhere")

    def test_nobody_but_the_owner_on_this_computer_may_ask(self):
        one = self.told("The gate is green.")
        for path in ("", f"/{one['id']}", f"/{one['id']}/source"):
            for token in (None, "wrong", self.tokens["laptop"]):
                self.refused((401, "unauthorized"), STATEMENTS + path, token=token)
            self.refused((403, "owner_is_local"), STATEMENTS + path,
                         headers={"X-Forwarded-For": "192.0.2.7"})

    def test_no_other_address_and_no_other_method_is_answered(self):
        one = self.told("The gate is green.")["id"]
        for method, path in (("PUT", ""), ("PUT", f"/{one}"), ("POST", f"/{one}"),
                             ("POST", f"/{one}/source"), ("GET", f"/{one}/sources"),
                             ("GET", f"/{one}/source/1"), ("GET", "/"), ("GET", "s"),
                             ("GET", f"/{one}/correct"), ("GET", f"/{one}/remove")):
            self.refused((404, "not_found"), STATEMENTS + path, method)


class TheLog(test_text_api.Asked):
    """The words that somebody looks for are those of a statement, which a person can have removed.
    The server's log has none of them, also of a request that is refused."""

    WORDS, QUERY = test_text_api.TheLog.WORDS, test_text_api.TheLog.QUERY
    logged, raw = test_text_api.TheLog.logged, test_text_api.TheLog.raw
    assertKept = test_text_api.TheLog.assertKept
    PATH = f"{STATEMENTS}?words={QUERY}"

    def test_a_question_that_is_answered(self):
        self.store.statements.write(
            "acme", {"day": "2026-03-12", "statements": [
                {"kind": "fact", "text": " ".join(self.WORDS), "whose": "quagga"}]},
            self.root, clock.of(self.store, "acme"), True)
        for path in (self.PATH, f"{STATEMENTS}?facts=1&whose=quagga&words={self.QUERY}"):
            status, answer, _ = self.ask(path)
            self.assertEqual((status, len(answer["statements"])), (200, 1))
            self.assertKept(self.logged(self.ask, path), f'"GET {STATEMENTS}?" 200 -')

    def test_no_answer_names_the_words_again(self):
        """Neither one that found nothing nor a refusal."""
        for path in (self.PATH, f"{self.PATH}&facts=1", f"{self.PATH}&limit=0",
                     f"{STATEMENTS}?kind={self.QUERY}", f"{STATEMENTS}?standing={self.QUERY}",
                     f"{STATEMENTS}?before={self.QUERY}", f"{STATEMENTS}?since={self.QUERY}"):
            answer = json.dumps(self.ask(path)[1])
            for word in self.WORDS:
                self.assertNotIn(word, answer)

    def test_a_question_that_is_refused(self):
        for path, status in ((f"{self.PATH}&limit=0", 400),
                             (f"{STATEMENTS}?kind={self.QUERY}", 400),
                             (f"/v1/owner/jobs/globex/statements?words={self.QUERY}", 404)):
            address = path.partition("?")[0]
            self.assertKept(self.logged(self.ask, path), f'"GET {address}?" {status} -')
        self.assertKept(self.logged(self.ask, self.PATH, token="wrong"),
                        f'"GET {STATEMENTS}?" 401 -')

    def test_a_question_that_fails_inside_the_server(self):
        for error, status, there in ((RuntimeError("no such thing"), 500, "RuntimeError"),
                                     (OSError("the disk is full"), 507, "the disk is full")):
            with self.subTest(status=status), \
                    mock.patch.object(type(self.store.statements), "listed", side_effect=error):
                self.assertKept(self.logged(self.ask, self.PATH), f"GET {STATEMENTS}? failed",
                                there, f'"GET {STATEMENTS}?" {status} -')

    def test_a_question_with_a_blank_in_its_address(self):
        """The library that reads the request complains of such a line and repeats it, or its last
        word where it takes that for the version."""
        said = ("a request for a search, for notes, for statements, for a piece of work, for "
                "windows or for a file could not be read")
        for request_line in (f"GET {STATEMENTS}?words={' '.join(self.WORDS)} HTTP/1.1",
                             f"GET {STATEMENTS}?words={' '.join(self.WORDS)}",
                             f"BREW {self.PATH} HTTP/1.1"):
            with self.subTest(request_line=request_line):
                method = request_line.partition(" ")[0]
                self.assertKept(self.logged(self.raw, request_line), said,
                                f'"{method} {STATEMENTS}?" ')

    def test_an_address_that_only_resembles_it_is_written_as_it_was_asked(self):
        for path in (STATEMENTS, f"{JOB}/understatements?words=one",
                     f"{STATEMENTS}/s_1?words=one"):
            with self.subTest(path=path):
                self.assertIn(f'"GET {path} HTTP/1.1" ', self.logged(self.ask, path))


if __name__ == "__main__":
    unittest.main()
