"""The owner's addresses for the notes of a job, asked of a real listener: what each one
answers, what it refuses, who may ask, and that two jobs never see each other's notes."""

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import app
from jobos.server import notes as notes_module
from jobos.server import store as store_module
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.statements import wording_of
from jobos.server.store import Store

OWNER = "owner-token-for-tests"
T0 = 1773483300   # 2026-03-14 10:15:00 UTC, the start of a period
INPUT, LATER_INPUT = "3f" * 32, "9a" * 32
DAY = "2026-03-14"
NOTES, BRIEF = "/v1/owner/jobs/acme/notes", "/v1/owner/jobs/acme/brief"
KIB = 1024

WHOLE = {"id", "kind", "title", "text", "characters", "meeting", "input", "day", "created",
         "changed"}
LISTED = (WHOLE - {"text"}) | {"excerpt"}


class Clock:
    """The server's clock, set by the test."""

    def __init__(self, now=float(T0)):
        self.now = now

    def __call__(self):
        return self.now


def brief(text="Acme Ltd makes anvils.", **more):
    return {"kind": "brief", "title": "Brief", "text": text, **more}


def day(text="Two meetings and a delivery.", title="A day of deliveries", **more):
    return {"kind": "day", "title": title, "text": text, "day": DAY, **more}


def fact(text="The build runs every night.", title="Builds", **more):
    return {"kind": "fact", "title": title, "text": text, **more}


def document(text="How anvils are tested.", title="handbook.txt", **more):
    return {"kind": "document", "title": title, "text": text, **more}


def padded(body, size):
    """A request's body of exactly `size` bytes: the JSON of `body` and white space."""
    data = json.dumps(body).encode()
    return data + b" " * (size - len(data))


class AddressCase(unittest.TestCase):
    """A real listener on a free loopback port, with records in a temporary place and a
    clock that the test moves. The jobs `acme` and `globex` have a computer each, and the
    two computers give their meetings the same identifiers."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = Clock()
        self.store = Store(self.root / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.service = Service(self.store, Archive(self.root), OWNER, clock=self.clock)
        # A recognizer is set, so that what is said of a waiting meeting does not depend
        # on what is installed where the tests run. It is never started here.
        self.service.settings = {"transcribe": {"engine": "command",
                                                "command": [sys.executable]}}
        self.server = make_server(self.service)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex")
        # A meeting is named for its minute and the first digits of its computer.
        with mock.patch.object(store_module.secrets, "token_hex",
                               side_effect=["ab1200000001", "ab1200000002"]):
            self.laptop, self.laptop_token = self.store.pair(
                self.store.invite("acme"), "laptop", "linux")
            self.other, _ = self.store.pair(self.store.invite("globex"), "other", "windows")

    def ask(self, method, path, body=None, token=OWNER, headers=None):
        """One request. Returns `(status, answer)`."""
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        connection = http.client.HTTPConnection(*self.server.server_address[:2], timeout=30)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def refused(self, expected, method, path, body=None, **more):
        """That a request is refused with this status and word. Returns the sentence."""
        status, answer = self.ask(method, path, body, **more)
        self.assertEqual((status, answer.get("error")), expected, (method, path, answer))
        self.assertEqual(set(answer), {"error", "message"})
        self.assertTrue(answer["message"])
        return answer["message"]

    def written(self, body, job="acme"):
        """A note written through the address, whole."""
        status, answer = self.ask("POST", f"/v1/owner/jobs/{job}/notes", body)
        self.assertIn(status, (200, 201), answer)
        return answer["note"]

    def listed(self, query="", job="acme"):
        status, answer = self.ask("GET", f"/v1/owner/jobs/{job}/notes{query}")
        self.assertEqual(status, 200, answer)
        self.assertEqual(set(answer), {"notes", "more"})
        return answer

    def titles(self, query="", job="acme"):
        return [note["title"] for note in self.listed(query, job)["notes"]]

    def meeting(self, client=None, start=T0, sound=INPUT):
        """A meeting put into the records as a pass would, or given other sound. Its transcript
        is ready."""
        client = client or self.laptop
        done = self.store.set_meetings(client.job, client.id, start, [
            {"start": start, "end": start + 900, "sound": sound}])
        [identifier] = done["added"] + done["changed"]
        self.store.mark_meeting(client.job, identifier, "ready")
        return identifier

    def of_meeting(self, identifier, text="The week was planned.", **more):
        return {"kind": "meeting", "title": "Weekly planning", "text": text,
                "meeting": identifier, "input": INPUT, **more}

    def page_key(self):
        status, answer = self.ask("POST", "/v1/owner/page-ticket")
        self.assertEqual(status, 201, answer)
        status, answer = self.ask("POST", "/v1/page/session", {"ticket": answer["ticket"]},
                                  token=None)
        self.assertEqual(status, 201, answer)
        return answer["key"]


class Writing(AddressCase):
    def test_a_note_is_added_and_answered_whole(self):
        status, answer = self.ask("POST", NOTES, fact())
        self.assertEqual((status, set(answer), answer["replaced"]), (201, {"note", "replaced"},
                                                                     False))
        note = answer["note"]
        self.assertRegex(note["id"], r"\An_[0-9a-f]{12}\Z")
        self.assertEqual(note, {
            "id": note["id"], "kind": "fact", "title": "Builds",
            "text": "The build runs every night.", "characters": 27, "meeting": None,
            "input": None, "day": None, "created": float(T0), "changed": float(T0)})
        self.assertEqual(self.ask("GET", f"{NOTES}/{note['id']}"), (200, {"note": note}))

    def test_the_brief_and_a_days_note_written_again_are_replaced(self):
        for first, second in ((brief(), brief("Acme Ltd makes and sells anvils.")),
                              (day(), day("Three meetings.", "A full day"))):
            self.clock.now = T0
            status, answer = self.ask("POST", NOTES, first)
            self.assertEqual((status, answer["replaced"]), (201, False))
            added = answer["note"]
            self.clock.now = T0 + 60
            status, answer = self.ask("POST", NOTES, second)
            self.assertEqual((status, set(answer), answer["replaced"]),
                             (200, {"note", "replaced"}, True))
            self.assertEqual(answer["note"], {
                **added, "title": second["title"], "text": second["text"],
                "characters": len(second["text"]), "changed": T0 + 60.0})
        self.assertEqual(len(self.listed()["notes"]), 2)
        self.assertEqual(self.written(day(day="2026-03-15"))["day"], "2026-03-15")
        self.assertEqual(len(self.listed()["notes"]), 3, "another day has a note of its own")

    def test_a_meetings_note_names_a_meeting_of_the_job_and_is_replaced_by_the_next(self):
        ours = self.meeting()
        theirs = self.meeting(self.other, start=T0 + 3600)
        said = self.refused((404, "no_meeting"), "POST", NOTES,
                            self.of_meeting("20260101T0000-none"))
        self.assertIn("20260101T0000-none", said)
        self.refused((404, "no_meeting"), "POST", NOTES, self.of_meeting(theirs))
        self.assertEqual(self.listed()["notes"], [])
        status, answer = self.ask("POST", NOTES, self.of_meeting(ours))
        self.assertEqual((status, answer["replaced"]), (201, False))
        added = answer["note"]
        self.assertEqual((added["meeting"], added["input"], added["day"]), (ours, INPUT, None))
        # The transcript is made anew from other sound, and the record is written from that.
        self.assertEqual(self.meeting(sound=LATER_INPUT), ours)
        self.clock.now += 60
        status, answer = self.ask("POST", NOTES, self.of_meeting(ours, "The month was planned.",
                                                                 input=LATER_INPUT))
        self.assertEqual((status, answer["replaced"]), (200, True))
        self.assertEqual(answer["note"], {**added, "text": "The month was planned.",
                                          "characters": 22, "input": LATER_INPUT,
                                          "changed": T0 + 60.0})
        self.refused((400, "bad_note"), "POST", NOTES, self.of_meeting(ours, input="3F" * 32))
        self.assertEqual(self.ask("GET", f"{NOTES}/{added['id']}")[1]["note"],
                         {**answer["note"], "began": T0, "until": T0 + 900})

    def test_a_fact_and_a_document_are_new_each_time_and_replaced_by_their_id(self):
        first, second = self.written(fact()), self.written(fact())
        paper = self.written(document())
        self.assertEqual(len({first["id"], second["id"], paper["id"]}), 3)
        self.clock.now += 60
        status, answer = self.ask("POST", NOTES, fact("Twice a night.", "Builds, anew",
                                                      id=first["id"]))
        self.assertEqual((status, answer["replaced"]), (200, True))
        self.assertEqual(answer["note"], {**first, "title": "Builds, anew",
                                          "text": "Twice a night.", "characters": 14,
                                          "changed": T0 + 60.0})
        self.assertIn("n_000000000000", self.refused(
            (404, "no_note"), "POST", NOTES, fact(id="n_000000000000")))
        said = self.refused((409, "other_kind"), "POST", NOTES, fact(id=paper["id"]))
        self.assertIn("document", said)
        said = self.refused((400, "bad_note"), "POST", NOTES, brief(id=paper["id"]))
        self.assertIn("again", said)
        self.assertEqual(self.ask("GET", f"{NOTES}/{paper['id']}")[1]["note"],
                         {**paper, "wording": wording_of(paper["text"])})
        self.assertEqual(len(self.listed()["notes"]), 3)

    def test_what_is_no_note_is_refused_with_a_sentence_that_says_in_what(self):
        for body, says in (
                (fact(title=" "), "title"), (fact(title="t" * 201), "201"),
                (fact(title="one\ntwo"), "one line"), (fact(""), "text"),
                (fact("a\0b"), "NUL"), (fact(kind="note"), "document"),
                (fact(day=DAY), "day"), (fact(titel="Builds"), "titel"),
                (fact(title=5), "title"), (fact(text=None), "text"),
                (day(day="2026-02-30"), "day"), (day(day="tomorrow"), "day"),
                ({"kind": "fact", "title": "Builds"}, "text")):
            said = self.refused((400, "bad_note"), "POST", NOTES, body)
            self.assertIn(says, said, body)
        self.assertEqual(self.listed()["notes"], [])
        # The next write finds the records as free as they were.
        self.assertEqual(self.ask("POST", NOTES, fact())[0], 201)
        self.assertEqual(self.titles(), ["Builds"])

    def test_a_title_and_a_text_are_stored_without_the_white_space_at_their_ends(self):
        note = self.written(fact("  indented\n\nand more \n\n", "  Builds \n"))
        self.assertEqual((note["title"], note["text"], note["characters"]),
                         ("Builds", "  indented\n\nand more", 20))

    def test_a_text_of_30000_characters_is_read_back_the_same_and_one_more_is_refused(self):
        long = "\u00e9" * 30_000
        sent = json.dumps(document(long)).encode()
        self.assertGreater(len(sent), 180_000, "each character takes six bytes as JSON")
        status, answer = self.ask("POST", NOTES, sent)
        self.assertEqual((status, answer["note"]["characters"]), (201, 30_000))
        status, read = self.ask("GET", f"{NOTES}/{answer['note']['id']}")
        self.assertEqual((status, read["note"]["text"]), (200, long))
        said = self.refused((400, "bad_note"), "POST", NOTES, document(long + "\u00e9"))
        self.assertIn("30001", said, "how long it is")
        self.assertIn("30000", said, "and how long it may be")
        self.assertEqual(len(self.listed()["notes"]), 1)

    def test_a_note_is_at_most_384_kib_and_every_other_request_64(self):
        status, answer = self.ask("POST", NOTES, padded(fact(), 384 * KIB))
        self.assertEqual((status, answer["note"]["title"]), (201, "Builds"))
        said = self.refused((413, "too_large"), "POST", NOTES, padded(fact(), 384 * KIB + 1))
        self.assertIn("384 KiB", said)
        self.assertEqual(len(self.listed()["notes"]), 1)
        # The others keep their limit, and say it.
        status, _ = self.ask("POST", "/v1/owner/jobs", padded({"slug": "beta"}, 64 * KIB))
        self.assertEqual(status, 201)
        for path, body in (("/v1/owner/jobs", {"slug": "gamma"}),
                           ("/v1/owner/invites", {"job": "acme"}),
                           (f"{NOTES}/{answer['note']['id']}/remove", {})):
            said = self.refused((413, "too_large"), "POST", path, padded(body, 64 * KIB + 1))
            self.assertIn("64 KiB", said, path)
        said = self.refused((413, "too_large"), "POST", "/v1/pair",
                            padded({"code": "AAAA-AAAA-AAAA"}, 64 * KIB + 1), token=None)
        self.assertIn("64 KiB", said)
        self.assertEqual([job["slug"] for job in self.store.jobs()], ["acme", "beta", "globex"])
        self.assertEqual(len(self.listed()["notes"]), 1, "and the note was not removed")
        self.assertEqual((app.MAX_JSON_BYTES, notes_module.BODY_BYTES), (64 * KIB, 384 * KIB))

    def test_the_longest_note_fits_a_request_however_its_characters_are_written(self):
        """A character past the basic plane takes twelve bytes where a client escapes what
        is not ASCII, and four as UTF-8. Both requests are within what a note may hold."""
        beyond = "\U00010000"
        longest = {"kind": "fact", "title": beyond * notes_module.TITLE_LIMIT,
                   "text": beyond * notes_module.TEXT_LIMIT}
        escaped = json.dumps(longest).encode()
        plain = json.dumps(longest, ensure_ascii=False).encode("utf-8")
        self.assertEqual((len(escaped) - len(json.dumps(fact("", "")).encode()),
                          len(plain) - len(json.dumps(fact("", "")).encode())),
                         (12 * 30_200, 4 * 30_200))
        self.assertLess(len(escaped), notes_module.BODY_BYTES)
        for sent in (escaped, plain):
            status, answer = self.ask("POST", NOTES, sent)
            self.assertEqual((status, answer["note"]["characters"]), (201, 30_000))
            status, read = self.ask("GET", f"{NOTES}/{answer['note']['id']}")
            self.assertEqual((read["note"]["title"], read["note"]["text"]),
                             (longest["title"], longest["text"]))

    def test_a_body_that_is_no_json_object_is_refused_as_everywhere(self):
        for body in (b"not JSON", b"[1]", b'"words"'):
            self.refused((400, "bad_json"), "POST", NOTES, body)
        self.refused((400, "bad_note"), "POST", NOTES, b"")
        self.assertEqual(self.listed()["notes"], [])

    def test_a_job_that_the_server_does_not_have_is_said_at_every_address(self):
        note = self.written(fact())
        for method, path, body in (
                ("GET", "/v1/owner/jobs/nowhere/notes", None),
                ("POST", "/v1/owner/jobs/nowhere/notes", fact()),
                ("GET", f"/v1/owner/jobs/nowhere/notes/{note['id']}", None),
                ("POST", f"/v1/owner/jobs/nowhere/notes/{note['id']}/remove", None),
                ("GET", "/v1/owner/jobs/nowhere/brief", None)):
            said = self.refused((404, "no_job"), method, path, body)
            self.assertIn("nowhere", said)
        self.assertEqual(self.store.notes.listed("nowhere"), ([], False))


class Reading(AddressCase):
    def test_a_note_is_read_whole_by_its_identifier(self):
        note = self.written(document())
        self.assertEqual(self.ask("GET", f"{NOTES}/{note['id']}"),
                         (200, {"note": {**note, "wording": wording_of(note["text"])}}))
        said = self.refused((404, "no_note"), "GET", f"{NOTES}/n_000000000000")
        self.assertIn("n_000000000000", said)

    def test_a_note_is_removed_and_answered_whole_as_it_was(self):
        note, kept = self.written(document()), self.written(fact())
        address = f"{NOTES}/{note['id']}/remove"
        self.assertEqual(self.ask("POST", address), (200, {"note": note}))
        self.refused((404, "no_note"), "POST", address)
        self.refused((404, "no_note"), "GET", f"{NOTES}/{note['id']}")
        self.assertEqual(self.titles(), ["Builds"])
        self.refused((404, "no_note"), "POST", f"{NOTES}/n_000000000000/remove")
        # Its body is read as that of a client's leaving is: an object, whatever it holds.
        address = f"{NOTES}/{kept['id']}/remove"
        for body in (b"not JSON", b"[1]"):
            self.refused((400, "bad_json"), "POST", address, body)
        self.assertEqual(self.titles(), ["Builds"], "what was refused removed nothing")
        self.assertEqual(self.ask("POST", address, {"why": "it is no longer so"}),
                         (200, {"note": kept}))
        self.assertEqual(self.listed(), {"notes": [], "more": False})

    def test_the_brief_of_a_job_is_answered_with_the_job_or_as_none(self):
        settings = {"description": "", "person": "", "others": []}
        self.assertEqual(self.ask("GET", BRIEF), (200, {
            "job": {"slug": "acme", "name": "Acme Ltd"}, "brief": None, "settings": settings}))
        self.written(fact("Acme Ltd makes anvils.", "Brief"))
        self.assertIsNone(self.ask("GET", BRIEF)[1]["brief"])
        note = self.written(brief())
        self.assertEqual(self.ask("GET", BRIEF), (200, {
            "job": {"slug": "acme", "name": "Acme Ltd"}, "brief": note, "settings": settings}))
        self.assertEqual(set(note), WHOLE)
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/globex/brief"), (200, {
            "job": {"slug": "globex", "name": "globex"}, "brief": None, "settings": settings}))

    def test_nothing_else_is_served_under_these_addresses(self):
        note = self.written(fact())
        for method, path in (("POST", f"{NOTES}/{note['id']}"), ("PUT", NOTES),
                             ("GET", f"{NOTES}/{note['id']}/remove"), ("POST", BRIEF),
                             ("PUT", BRIEF), ("GET", f"{BRIEF}/more"),
                             ("GET", f"{NOTES}/{note['id']}/remove/again"),
                             ("POST", f"{NOTES}/{note['id']}/remove/again")):
            status, answer = self.ask(method, path, fact("Anew.") if method != "GET" else None)
            self.assertEqual((status, answer["error"]), (404, "not_found"), (method, path))
        self.assertEqual(self.ask("GET", f"{NOTES}/{note['id']}")[1]["note"], note)
        self.assertEqual(len(self.listed()["notes"]), 1)


class Listing(AddressCase):
    def one_of_each(self):
        """A note of every kind, a minute apart, the brief first."""
        for body in (brief(), self.of_meeting(self.meeting()), day(), fact(), document()):
            self.written(body)
            self.clock.now += 60
        return ["handbook.txt", "Builds", "A day of deliveries", "Weekly planning", "Brief"]

    def test_the_list_has_the_newest_change_first_and_an_excerpt_for_each_text(self):
        newest_first = self.one_of_each()
        answer = self.listed()
        self.assertEqual([note["title"] for note in answer["notes"]], newest_first)
        self.assertIs(answer["more"], False)
        self.written(brief("About anvils. " * 30))
        newest = self.listed()["notes"][0]
        self.assertEqual(set(newest), LISTED)
        self.assertEqual((newest["title"], newest["characters"]), ("Brief", 419))
        self.assertEqual(newest["excerpt"], ("About anvils. " * 30)[:300])
        self.assertEqual(self.listed(job="globex"), {"notes": [], "more": False})

    def test_the_record_of_a_meeting_alone_has_its_time_as_long_as_the_job_has_that(self):
        """What the list of meetings tells of it. A day's note names a day and has none."""
        self.one_of_each()
        met = self.ask("GET", "/v1/owner/jobs/acme/meetings")[1]["meetings"][0]
        kept = self.listed()["notes"]
        self.assertEqual([(note["kind"], note["began"], note["until"])
                          for note in kept if "began" in note or "until" in note],
                         [("meeting", met["began"], met["until"])])
        self.store.set_meetings("acme", self.laptop.id, T0, [])
        [gone] = self.listed("?kind=meeting")["notes"]
        whole = self.ask("GET", f"{NOTES}/{gone['id']}")[1]["note"]
        self.assertEqual(whole["meeting"], met["id"])
        for note in (gone, whole):
            self.assertFalse({"began", "until"} & set(note), note)

    def test_a_question_finds_by_words_whatever_their_case(self):
        self.written(fact("The budget is decided in the spring.", "Planning"))
        self.written(fact("Nothing is decided yet.", "Planning the week"))
        self.written(fact("Holds \u00e0\u00e9\u00ee\u00f5\u00fc.", "Letters"))
        self.assertEqual(self.titles("?words=planning+budget"), ["Planning"])
        self.assertEqual(self.titles("?words=BUDGET%20Planning"), ["Planning"])
        self.assertEqual(self.titles("?words=planning&words=budget"), ["Planning"])
        self.assertEqual(sorted(self.titles("?words=decided")),
                         ["Planning", "Planning the week"])
        self.assertEqual(self.titles("?words=planning+absent"), [])
        self.assertEqual(self.titles("?words=%C3%80%C3%89%C3%8E%C3%95%C3%9C"), ["Letters"])
        self.assertEqual(len(self.titles("?words=")), 3)

    def test_a_question_narrows_by_kind_by_time_by_meeting_and_by_day(self):
        self.one_of_each()      # at T0, and 60, 120, 180 and 240 seconds after it
        meeting = self.store.meetings("acme")[0]["id"]
        self.assertEqual(self.titles("?kind=fact"), ["Builds"])
        self.assertEqual(self.titles("?kind=brief"), ["Brief"])
        self.assertEqual(self.titles(f"?since={T0 + 180}"), ["handbook.txt", "Builds"])
        self.assertEqual(self.titles(f"?since={T0 + 180}.5"), ["handbook.txt"])
        self.assertEqual(self.titles(f"?meeting={meeting}"), ["Weekly planning"])
        self.assertEqual(self.titles("?meeting=20260101T0000-none"), [])
        self.assertEqual(self.titles(f"?day={DAY}"), ["A day of deliveries"])
        self.assertEqual(self.titles("?day=2026-03-15"), [])
        self.assertEqual(self.titles(f"?kind=day&day={DAY}&words=deliveries&since={T0}"),
                         ["A day of deliveries"])
        self.assertEqual(self.titles(f"?kind=fact&day={DAY}"), [])

    def test_twenty_are_given_unless_a_limit_of_one_to_a_hundred_asks_otherwise(self):
        for number in range(20):
            self.written(fact(title=f"note {number}"))
            self.clock.now += 1
        answer = self.listed()
        self.assertEqual((len(answer["notes"]), answer["more"]), (20, False))
        self.written(fact(title="note 20"))
        answer = self.listed()
        self.assertEqual((len(answer["notes"]), answer["more"]), (20, True))
        self.assertEqual(answer["notes"][0]["title"], "note 20")
        answer = self.listed("?limit=21")
        self.assertEqual((len(answer["notes"]), answer["more"]), (21, False))
        answer = self.listed("?limit=100")
        self.assertEqual((len(answer["notes"]), answer["more"]), (21, False))
        answer = self.listed("?limit=1")
        self.assertEqual(([note["title"] for note in answer["notes"]], answer["more"]),
                         (["note 20"], True))
        answer = self.listed("?limit=2&words=note+19")
        self.assertEqual(([note["title"] for note in answer["notes"]], answer["more"]),
                         (["note 19"], False))

    def test_a_value_that_its_key_does_not_take_is_refused(self):
        self.written(fact())
        for query, key in (("kind=note", "kind"), ("limit=0", "limit"), ("limit=101", "limit"),
                           ("limit=ten", "limit"), ("day=2026-02-30", "day"),
                           ("day=tomorrow", "day"), ("since=soon", "since"),
                           ("since=nan", "since"), ("kind=fact&limit=0", "limit")):
            said = self.refused((400, "bad_query"), "GET", f"{NOTES}?{query}")
            self.assertIn(key, said, query)


class WhoMayAsk(AddressCase):
    def test_every_address_is_the_owners_alone_and_no_page_key_reads_or_writes_there(self):
        note = self.written(fact())
        self.written(brief())
        key = self.page_key()
        for method, path in (("GET", NOTES), ("POST", NOTES), ("GET", f"{NOTES}/{note['id']}"),
                             ("POST", f"{NOTES}/{note['id']}/remove"), ("GET", BRIEF)):
            body = document("Written by another.") if method == "POST" else None
            for token, headers, refusal in (
                    (None, {}, (401, "unauthorized")), ("wrong", {}, (401, "unauthorized")),
                    (self.laptop_token, {}, (401, "unauthorized")),
                    (OWNER, {"X-Forwarded-For": "192.0.2.7"}, (403, "owner_is_local")),
                    (OWNER, {"Forwarded": "for=192.0.2.7"}, (403, "owner_is_local")),
                    (key, {}, (403, "page_reads"))):
                self.refused(refusal, method, path, body, token=token, headers=headers)
        self.assertEqual(sorted(self.titles()), ["Brief", "Builds"],
                         "nothing was written and nothing removed")
        self.assertEqual(self.ask("GET", "/v1/owner/jobs", token=key)[0], 200,
                         "the key is one that reads what the page shows")


class Marks(AddressCase):
    """What the list of a job's meetings, and one meeting, say of the meeting's record."""

    def marks(self, job="acme"):
        """The marks of the job's meetings, as the list and as each meeting alone gives
        them: the two always agree."""
        status, answer = self.ask("GET", f"/v1/owner/jobs/{job}/meetings")
        self.assertEqual(status, 200, answer)
        found = []
        for meeting in answer["meetings"]:
            status, alone = self.ask("GET", f"/v1/owner/jobs/{job}/meetings/{meeting['id']}")
            self.assertEqual((status, alone["meeting"]), (200, meeting))
            found.append((meeting["record"], meeting["note"]))
        return found

    def test_a_meeting_says_whether_a_record_of_it_exists_and_of_which_input(self):
        identifier = self.meeting()
        status, answer = self.ask("GET", "/v1/owner/jobs/acme/meetings")
        self.assertEqual(answer, {"meetings": [{
            "id": identifier, "client": self.laptop.id, "start": T0, "end": T0 + 900,
            "began": T0, "ended": T0 + 900, "until": T0 + 900, "minutes": 15,
            "long": False, "transcript": "ready", "reason": None, "input": INPUT,
            "wording": None, "record": "none", "note": None, "statements": "none",
            "to_read": False}], "reading": False}, "and no file of a transcript")
        self.assertEqual(self.marks(), [("none", None)])
        note = self.written(self.of_meeting(identifier))
        self.assertEqual(self.marks(), [("current", note["id"])])
        # The meeting gets other sound: a segment arrived late, and its transcript is made
        # again. The record was made from what the meeting had before.
        self.assertEqual(self.meeting(sound=LATER_INPUT), identifier)
        self.assertEqual(self.marks(), [("older", note["id"])])
        self.written(self.of_meeting(identifier, "Planned anew.", input=LATER_INPUT))
        self.assertEqual(self.marks(), [("current", note["id"])])
        self.assertEqual(self.ask("POST", f"{NOTES}/{note['id']}/remove")[0], 200)
        self.assertEqual(self.marks(), [("removed", None)])

    def test_a_record_of_an_input_that_the_meeting_never_had_is_refused(self):
        identifier = self.meeting()
        self.refused((409, "stale"), "POST", NOTES,
                     self.of_meeting(identifier, input=LATER_INPUT))
        self.assertEqual(self.marks(), [("none", None)])

    def test_each_meeting_of_the_list_has_its_own_mark(self):
        first, second, third = (self.meeting(start=T0 + number * 3600) for number in range(3))
        note = self.written(self.of_meeting(second))
        old = self.written(self.of_meeting(third))
        self.assertEqual(self.meeting(start=T0 + 2 * 3600, sound=LATER_INPUT), third)
        self.written(day())
        self.written(fact())
        self.assertEqual(self.marks(), [("none", None), ("current", note["id"]),
                                        ("older", old["id"])])
        status, answer = self.ask("GET", f"/v1/owner/jobs/acme/meetings?start={T0 + 3600}"
                                         f"&end={T0 + 7200}")
        self.assertEqual([(meeting["id"], meeting["record"]) for meeting in answer["meetings"]],
                         [(second, "current")])

    def test_the_notes_are_asked_once_for_the_whole_list(self):
        for number in range(3):
            self.written(self.of_meeting(self.meeting(start=T0 + number * 3600)))
        notes = self.store.notes
        with mock.patch.object(notes, "marked", wraps=notes.marked) as marked, \
                mock.patch.object(notes, "note", wraps=notes.note) as read, \
                mock.patch.object(notes, "listed", wraps=notes.listed) as listed:
            status, answer = self.ask("GET", "/v1/owner/jobs/acme/meetings")
        self.assertEqual([meeting["record"] for meeting in answer["meetings"]], ["current"] * 3)
        self.assertEqual((marked.call_count, read.call_count, listed.call_count), (1, 0, 0))

    def test_a_note_of_another_jobs_meeting_of_the_same_identifier_marks_nothing(self):
        identifier = self.meeting()
        self.assertEqual(self.meeting(self.other), identifier, "one identifier in both jobs")
        theirs = self.written(self.of_meeting(identifier), job="globex")
        self.assertEqual(self.marks(), [("none", None)])
        self.assertEqual(self.marks("globex"), [("current", theirs["id"])])
        ours = self.written(self.of_meeting(identifier))
        self.assertEqual(self.meeting(sound=LATER_INPUT), identifier)
        self.assertEqual(self.marks(), [("older", ours["id"])])
        self.assertEqual(self.marks("globex"), [("current", theirs["id"])])
        self.assertEqual(self.ask("POST", f"{NOTES}/{ours['id']}/remove")[0], 200)
        self.assertEqual(self.marks("globex"), [("current", theirs["id"])])

    def test_a_page_key_reads_the_marks_with_the_meetings_and_not_the_text_of_the_note(self):
        """The page shows a job's meetings, so its key reads them as before. What it gets
        of a record there is the mark, the title and the note's identifier, which opens nothing
        to it. The record has an address of its own (`tests/test_page_records.py`). Of a single
        meeting it is also told whether a run was asked for a record."""
        identifier = self.meeting()
        note = self.written(self.of_meeting(identifier))
        key = self.page_key()
        status, answer = self.ask("GET", "/v1/owner/jobs/acme/meetings", token=key)
        self.assertEqual(status, 200)
        [meeting] = answer["meetings"]
        self.assertEqual((meeting["record"], meeting["note"]), ("current", note["id"]))
        status, answer = self.ask("GET", f"/v1/owner/jobs/acme/meetings/{identifier}",
                                  token=key)
        self.assertEqual((status, answer["meeting"]), (200, {**meeting, "handed": None}))
        self.assertNotIn(note["text"], json.dumps(answer))
        self.refused((403, "page_reads"), "GET", f"{NOTES}/{note['id']}", token=key)
        self.refused((403, "page_reads"), "GET", f"{NOTES}?meeting={identifier}", token=key)


class TwoJobs(AddressCase):
    def test_two_jobs_never_see_replace_or_remove_each_others_notes(self):
        """Also where both have notes of the same kinds, titles, days and meetings."""
        meeting = self.meeting()
        self.assertEqual(self.meeting(self.other), meeting, "one identifier in both jobs")
        written = {}
        for job, makes in (("acme", "anvils"), ("globex", "rockets")):
            written[job] = [self.written(body, job) for body in (
                brief(f"We make {makes}."), self.of_meeting(meeting, f"We spoke of {makes}."),
                day(f"A day of {makes}."), fact(f"Our {makes} are heavy."),
                document(f"All about {makes}."))]
        theirs = {note["id"]: note for note in written["globex"]}
        self.assertEqual(len(theirs), 5)

        def of_globex():
            return {note["id"]: self.store.notes.note("globex", note["id"])
                    for note in self.store.notes.listed("globex")[0]}

        # Reading
        self.assertEqual(len(self.listed()["notes"]), 5)
        self.assertEqual(self.titles("?words=rockets"), [])
        self.assertEqual(len(self.titles("?words=anvils")), 5)
        for query in ("?kind=brief", f"?meeting={meeting}", f"?day={DAY}"):
            [found] = self.listed(query)["notes"]
            self.assertIn("anvils", found["excerpt"], query)
        self.assertEqual(self.ask("GET", BRIEF)[1]["brief"]["text"], "We make anvils.")
        for identifier in theirs:
            self.refused((404, "no_note"), "GET", f"{NOTES}/{identifier}")

        # Replacing
        self.clock.now += 60
        for body in (brief("Anew."), self.of_meeting(meeting, "Anew."), day("Anew."),
                     fact("Anew.", id=written["acme"][3]["id"]),
                     document("Anew.", id=written["acme"][4]["id"])):
            status, answer = self.ask("POST", NOTES, body)
            self.assertEqual((status, answer["replaced"]), (200, True), body["kind"])
        for note in written["globex"][3:]:
            self.refused((404, "no_note"), "POST", NOTES,
                         {"kind": note["kind"], "title": "Taken", "text": "Over.",
                          "id": note["id"]})
        self.assertEqual(of_globex(), theirs)

        # Removing
        for identifier in theirs:
            self.refused((404, "no_note"), "POST", f"{NOTES}/{identifier}/remove")
        for note in written["acme"]:
            self.assertEqual(self.ask("POST", f"{NOTES}/{note['id']}/remove")[0], 200)
        self.assertEqual(self.listed(), {"notes": [], "more": False})
        self.assertIsNone(self.ask("GET", BRIEF)[1]["brief"])
        self.assertEqual(of_globex(), theirs)
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/globex/brief")[1]["brief"],
                         written["globex"][0])
        self.assertEqual(len(self.listed(job="globex")["notes"]), 5)


if __name__ == "__main__":
    unittest.main()
