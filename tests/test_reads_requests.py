"""What agents have read, at the listener (`jobos.server.reads_api`): which answer leaves a line,
whose name it has, and the two requests of the owner about the lines."""

import http.client
import json
import re
import threading
import unittest
from unittest import mock
from urllib.parse import quote

from jobos import ring
from jobos.server import app, downloads, page, reads, reads_api, text_engines
from tests import test_server_tasks as chats
from tests.said_case import Meetings
from tests.test_usage_server import Running
from tests.text_search_case import OWNER, T0, WAITS, P, Served

JOB = "/v1/owner/jobs/acme"
DAY = 86400
MIDNIGHT = T0 - 14 * 3600       # of 2026-03-14 by UTC


class Case(Meetings, Served):
    """The server with the job `acme` and the computer `studio`. A picture is a text here."""

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.service.frame = lambda job, query: b"a picture"
        # Words are read here, whatever recognizer this computer has.
        patch = mock.patch.object(text_engines, "choose", return_value=(None, None))
        patch.start()
        self.addCleanup(patch.stop)

    def goes_on(self):
        """Have the last meeting of the computer be one that may still be going on. The end that the
        records have of it lies ahead, and its first five minutes were recorded and heard."""
        last = self.began[self.studio.id][-1]
        last["open"] = True
        self.store.set_meetings("acme", self.studio.id, 0, self.began[self.studio.id])
        name = self.recorded(last["start"], last["start"] + P, track=ring.AUDIO)["name"]
        file = self.store.segment(self.studio.id, name)
        self.store.note_sound(self.studio.id, "acme", name, last["start"], file["sha256"],
                              {"far": 900_000, "near": 0, "seconds": float(P)})
        self.assertTrue(self.store.heard.write(file, {
            "turns": [{"start": 5.0, "end": 9.0, "side": "me", "text": "We start on Monday."}],
            "seconds": float(P), "engine": "example", "model": None, "language": "en"}))

    def agent(self, what, name="Claude Code", token=OWNER, method="GET", body=None, status=200,
              job=JOB, **more):
        """What a request about the job gives an agent of this name. A line is left once the answer
        is sent, and the next request of the connection is read after that."""
        headers = {"Authorization": f"Bearer {token}", **more}
        if name is not None:
            headers["X-JobOS-Agent"] = quote(name)
        connection = http.client.HTTPConnection(*self.address, timeout=60)
        self.addCleanup(connection.close)
        connection.request(method, f"{job}/{what}", body and json.dumps(body), headers)
        response = connection.getresponse()
        self.assertEqual(response.status, status)
        answer = response.read()
        connection.request("GET", "/v1/health")
        self.assertEqual(json.loads(connection.getresponse().read())["ok"], True)
        return answer

    def rows(self):
        """The lines that were left since this was last asked: the agent, the word, the time and
        the pairing."""
        self.store.reads.write()
        found = [tuple(row) for row in self.store._connection.execute(
            "SELECT agent, what, first, last, client FROM reads ORDER BY number")]
        self.store.reads.clear("acme", "command")
        return found

    def left(self, what, **more):
        """The one line that this request leaves, without the agent."""
        self.agent(what, **more)
        [(_, *line)] = self.rows()
        return tuple(line)


class Given(Case):
    """Each answer that gives something leaves a line of what that was."""

    def test_the_words_on_the_screen(self):
        self.shown(T0, (0, "example"), ended=T0 + P)
        self.assertEqual(self.left(f"activity?start={T0}&end={T0 + 60.5}"),
                         ("words", T0, T0 + 60.5, self.studio.id))

    def test_words_are_of_the_computer_of_which_the_most_was_read(self):
        other = self.paired("laptop")
        self.shown(T0, (0, "example"), ended=T0 + 60)
        self.shown(T0, (0, "example"), ended=T0 + P, client=other)
        self.assertEqual(self.left(f"activity?start={T0}&end={T0 + P}"),
                         ("words", T0, T0 + P, other.id))
        self.assertEqual(self.left(f"activity?start={T0}&end={T0 + P}&client={self.studio.id}"),
                         ("words", T0, T0 + P, self.studio.id))

    def test_words_that_are_read_in_part_are_words(self):
        self.shown(T0, (0, "example"), (60, WAITS), ended=T0 + P)
        self.assertEqual(self.left(f"activity?start={T0}&end={T0 + P}")[0], "words")

    def test_a_text_of_screens_that_are_not_read_says_when_there_are_recordings(self):
        self.recorded(T0, T0 + P)
        self.assertEqual(self.left(f"activity?start={T0}&end={T0 + P}"),
                         ("recorded", T0, T0 + P, self.studio.id))
        self.agent(f"activity?start={T0 + P}&end={T0 + 2 * P}")
        self.assertEqual(self.rows(), [], "of which there are none")

    def test_a_picture(self):
        self.recorded(T0, T0 + P)
        for at in (T0 + 17, T0 + 17.204):
            self.assertEqual(self.left(f"frame?at={at}"), ("picture", at, at, self.studio.id))
        self.assertEqual(self.left("frame?at=1000"), ("picture", 1000, 1000, None),
                         "of a computer that nobody can tell")

    def test_a_picture_of_a_named_computer(self):
        other = self.paired("laptop")
        self.recorded(T0, T0 + P)
        self.recorded(T0, T0 + P, client=other)
        self.assertEqual(self.left(f"frame?at={T0}&client={other.id}")[3], other.id)

    def test_what_was_said_in_a_meeting(self):
        met = self.meeting(T0, (5, "me", "We start on Monday."))
        self.assertEqual(self.left(f"meetings/{met}"), ("said", T0, T0 + 3600, self.studio.id))

    def test_what_was_said_so_far_in_a_meeting_that_goes_on(self):
        """Its words are given to whoever says that it knows of such meetings, also a second time by
        their wording. Nobody else is given one, and the list leaves it out for them."""
        met = self.meeting(T0, (5, "me", "We start on Monday."))
        self.goes_on()
        for what in (f"meetings/{met}", "meetings"):
            self.agent(what)
        self.assertEqual(self.rows(), [])
        said = ("said", T0, T0 + P, self.studio.id)
        wording = json.loads(self.agent(f"meetings/{met}?open=1"))["meeting"]["wording"]
        self.assertEqual(self.rows(), [("Claude Code", *said)])
        self.assertEqual(self.left(f"meetings/{met}?open=1&wording={wording}"), said)
        self.assertEqual(self.left("meetings?open=1"), ("meetings", None, None, None))

    def test_a_meeting_without_a_word_gives_nothing(self):
        silent = self.meeting(T0)
        waits = self.meeting(T0 + 7200, state="waiting")
        for met in (silent, waits):
            self.agent(f"meetings/{met}")
        self.assertEqual(self.rows(), [])

    def test_the_times_of_recordings_and_of_meetings(self):
        for what in ("timeline", "meetings"):
            self.agent(f"{what}?start={MIDNIGHT}&end={MIDNIGHT + DAY}")
        self.assertEqual(self.rows(), [], "there are none")
        self.recorded(T0, T0 + P)
        self.meeting(T0)
        self.assertEqual(self.left(f"timeline?start={MIDNIGHT}&end={MIDNIGHT + DAY}"),
                         ("recorded", MIDNIGHT, MIDNIGHT + DAY, self.studio.id))
        self.assertEqual(self.left("timeline"), ("recorded", None, None, self.studio.id))
        self.assertEqual(self.left(f"meetings?start={MIDNIGHT}&end={MIDNIGHT + DAY}"),
                         ("meetings", MIDNIGHT, MIDNIGHT + DAY, None))

    def test_a_search_is_told_with_its_days_and_never_with_its_words(self):
        for what, word in (("search", "search"), ("said", "search_said")):
            with self.subTest(search=what):
                self.assertEqual(self.left(f"{what}?words=salary"), (word, None, None, None))
                self.assertEqual(self.left(f"{what}?words=salary&start={T0}&end={T0 + 60}"),
                                 (word, T0, T0 + 60, None))
                self.assertEqual(self.left(f"{what}?words=salary&start={T0}"),
                                 (word, T0, None, None))
        self.agent("search?words=salary")
        self.store.reads.write()
        for file in self.root.glob("server.db*"):
            self.assertNotIn(b"salary", file.read_bytes())

    def test_notes_have_the_time_of_a_day_or_of_a_meeting(self):
        self.agent("notes")
        self.assertEqual(self.rows(), [], "there are none")
        early, met = (self.meeting(start, (5, "me", "We start on Monday."))
                      for start in (T0 - 5 * 3600, T0))

        def written(**note):
            return self.store.notes.write("acme", {"title": "Yards", "text": "It says so.",
                                                   **note})[0]["id"]

        day = written(kind="day", day="2026-03-13")
        meeting = written(kind="meeting", meeting=met, input=f"{T0:064x}")
        gone = written(kind="meeting", meeting=early, input=f"{T0 - 5 * 3600:064x}")
        fact = written(kind="fact")
        # The sound of the first meeting is judged anew, and no meeting is found in it any more.
        self.store.set_meetings("acme", self.studio.id, 0, self.began[self.studio.id][1:])
        self.assertEqual(self.left("notes?words=says"), ("notes", None, None, None))
        for note, time in ((day, (MIDNIGHT - DAY, MIDNIGHT, None)),
                           (meeting, (T0, T0 + 3600, self.studio.id)),
                           (gone, (T0 - 5 * 3600, T0 - 5 * 3600, None)),
                           (fact, (None, None, None))):
            with self.subTest(note=note):
                self.assertEqual(self.left(f"notes/{note}"), ("notes", *time))
                if time[0] is not None:
                    of = "day=2026-03-13" if note == day else \
                        f"meeting={met if note == meeting else early}"
                    self.assertEqual(self.left(f"record?{of}"), ("notes", *time))
        self.agent("record?day=2026-03-12")
        self.assertEqual(self.rows(), [], "there is none")
        # A record can be there before the server knows that its meeting is over.
        self.goes_on()
        self.assertEqual(self.left(f"notes/{meeting}"), ("notes", T0, T0 + P, self.studio.id))

    def test_the_memory_of_the_job(self):
        self.agent("statements")
        self.assertEqual(self.rows(), [], "there is none")
        [answer] = self.store.statements.write("acme", {
            "writer": "chat", "day": "2026-03-13",
            "statements": [{"kind": "decision", "text": "It starts."}]}, self.data,
            reads_api.clock.of(self.store, "acme"))["answers"]
        for what in ("statements", f"statements/{answer['written']['id']}"):
            self.assertEqual(self.left(what), ("statements", None, None, None))

    def test_what_colleagues_asked_and_the_replies(self):
        for what in ("tasks", "tasks?state=open"):
            self.agent(what)
        self.assertEqual(self.rows(), [], "nobody asked anything")
        self.store.tasks.file("acme", self.studio.id, chats.delivery(chats.read(chats.said(5))))
        [task] = self.store.tasks.tasks("acme")
        for what in ("tasks", "tasks?state=new", f"tasks/{task['id']}",
                     f"tasks/{task['id']}?as=chat"):
            with self.subTest(what=what):
                self.assertEqual(self.left(what), ("tasks", None, None, None))
        self.agent("tasks?state=closed")
        self.agent("tasks/999", status=404)
        self.assertEqual(self.rows(), [])
        told = reads.WHAT["tasks"]
        self.assertEqual((told.said, told.once, told.often.format(2)), (
            "what colleagues asked, and the replies", "the questions of colleagues once",
            "the questions of colleagues 2 times"))


    def test_what_a_look_is_given_of_a_chat(self):
        self.store.tasks.file("acme", self.studio.id, chats.delivery(chats.read(chats.said(5))))
        place = "acme", "teams", chats.CHAT
        with self.store.transaction() as db:
            look = self.store.looks._begin(db, place, self.store.tasks.tasks("acme"),
                                           self.store.clock(), None)
        self.assertEqual(self.left(f"looks/{look}"), ("tasks", None, None, None))

    def test_what_was_written_since_with_which_a_reply_is_refused(self):
        self.store.tasks.file("acme", self.studio.id, chats.delivery(chats.read(chats.said(5))))
        [task] = self.store.tasks.tasks("acme")
        reply = {"tasks": [task["id"]], "outcome": "reply", "writer": "chat",
                 "text": "It is done.", "seen": str(chats.SINCE + 4)}

        def sends(status, **changes):
            answer = self.agent("tasks/settle", method="POST", body={**reply, **changes},
                                status=status)
            return json.loads(answer).get("error"), [row[1:] for row in self.rows()]
        self.assertEqual(sends(409), ("went_on", [("tasks", None, None, None)]))
        self.assertEqual(sends(404, tasks=[999]), ("no_task", []))
        self.store.tasks.close("acme", task["id"], "dismissed")
        self.assertEqual(sends(409), ("closed", []), "that holds no word of the chat")


class NoLine(Case):
    def test_an_answer_to_the_page(self):
        """Also where a browser sent the header, which the page does not."""
        self.recorded(T0, T0 + P)
        for name in (None, "Hermes"):
            key = self.service.page.exchange(self.service.page.ticket())
            self.agent(f"frame?at={T0}", name=name, token=key,
                       Host=f"127.0.0.1:{self.address[1]}")
        self.assertEqual(self.rows(), [])

    def test_a_look_that_a_tool_takes_for_itself(self):
        for name in ("Hermes", None):
            self.agent("search?words=yard", name=name, **{"X-JobOS-Handed-On": "no"})
        self.assertEqual(self.rows(), [])
        self.agent("search?words=yard", **{"X-JobOS-Handed-On": "yes"})
        self.assertEqual(len(self.rows()), 1)

    def test_a_request_that_is_refused(self):
        for what, status in (("meetings/20260314T1400-abcd", 404), ("search?words=", 400),
                             ("notes/n_000000000000", 404), ("nothing", 404)):
            self.agent(what, status=status)
        self.agent("frame?at=1", job="/v1/owner/jobs/globex/", status=404)
        self.assertEqual(self.rows(), [])

    def test_a_request_that_writes(self):
        note = {"kind": "fact", "title": "Yards", "text": "Two of them."}
        self.agent("notes", method="POST", body=note, status=201)
        self.assertEqual(self.rows(), [])

    def test_a_download_that_a_person_asks_for(self):
        self.service.downloads = downloads.Downloads(self.store, self.service.archive)
        self.agent("downloads")
        self.assertEqual(self.rows(), [])

    def test_the_addresses_with_which_the_tools_find_their_way(self):
        self.recorded(T0, T0 + P)
        for what in ("segments", "clock", "deletions", "text", "brief"):
            self.agent(what)
        for what in ("jobs", "clients"):
            self.agent(what, job="/v1/owner")
        self.assertEqual(self.rows(), [])

    def test_every_address_of_a_job_leaves_a_line_or_has_a_reason_to_leave_none(self):
        """Whoever has the listener answer something new decides what a person is told of it. The
        addresses are those that the listener's own text and the list of the page name."""
        text = app.__doc__ + "".join(pattern.pattern for pattern in page.READS)
        words = set(re.findall(r"GET +/v1/owner/jobs/<job>/([a-z]+)", text))
        words |= set(re.findall(r"/v1/owner/jobs/\[\^/\]\+/([a-z]+)", text))
        self.assertGreater(len(words), 20)
        self.assertEqual(words, {*reads_api.GIVES, *reads_api.SILENT})
        self.assertEqual(set(reads_api.GIVES) & set(reads_api.SILENT), set())
        self.assertTrue(all(reads_api.SILENT.values()))


class Name(Case):
    def test_a_program_that_does_not_say_who_it_is_leaves_a_line_all_the_same(self):
        """A Hermes that runs on with an older copy of the plugin reads as much as a new one."""
        self.recorded(T0, T0 + P)
        self.agent(f"frame?at={T0}", name=None)
        self.assertEqual(self.rows(), [("a program that gives no name", "picture", T0, T0,
                                        self.studio.id)])

    def test_a_name_is_kept_as_it_prints_on_one_line(self):
        for given, kept in (("Claude Code", "Claude Code"), ("  Codex \r\n CLI\x07 ", "Codex CLI"),
                            ("Агент 007", "Агент 007"), ("a\u202eb\u200bc", "a b c"),
                            ("x" * 90, "x" * 60), ("y" * 59 + " z", "y" * 59),
                            ("", "an agent over MCP"), ("\x00\x1b", "an agent over MCP")):
            with self.subTest(given=given):
                self.assertEqual(reads_api.named(quote(given)), kept)
        self.assertEqual(reads_api.named("%ff%zz"), "\ufffd%zz")

    def test_the_header_names_the_agent_of_the_line(self):
        for name in ("Hermes", "Ein Agént", ""):
            self.agent("search?words=yard", name=name)
        self.assertEqual([agent for agent, *_ in self.rows()],
                         ["Hermes", "Ein Agént", "an agent over MCP"])


class Harmless(Case):
    def test_a_line_that_cannot_be_made_fails_no_request(self):
        with mock.patch.dict(reads_api.GIVES, {"search": mock.Mock(side_effect=KeyError("x"))}), \
                self.assertLogs("jobos.server", "ERROR") as logged:
            self.assertIn(b"places", self.agent("search?words=salary"))
        self.assertIn("what an agent was given could not be noted", logged.output[0])
        self.assertNotIn("salary", "".join(logged.output))
        self.assertEqual(self.rows(), [])

    def test_the_answer_is_sent_before_the_line_is_made(self):
        going, asked = threading.Event(), threading.Event()
        self.addCleanup(going.set)

        def slow(*args):
            asked.set()
            going.wait(60)

        with mock.patch.dict(reads_api.GIVES, {"search": slow}):
            connection = http.client.HTTPConnection(*self.address, timeout=30)
            self.addCleanup(connection.close)
            connection.request("GET", f"{JOB}/search?words=yard", headers={
                "Authorization": f"Bearer {OWNER}", "X-JobOS-Agent": "Hermes"})
            self.assertIn(b"places", connection.getresponse().read())
            self.assertTrue(asked.wait(30))
            going.set()


class Asked(Case):
    """The two requests of the owner."""

    def setUp(self):
        super().setUp()
        self.agent(f"search?words=yard&start={T0}&end={T0 + 60}")
        self.agent("notes", name="Hermes")
        self.store.reads.leave("acme", "Hermes", "words", T0 - DAY, T0 - DAY + 60, None)
        self.store.reads.write()
        self.edges = f"{MIDNIGHT},{MIDNIGHT + DAY}"

    def told(self, query, status=200):
        got, answer, _ = self.ask(f"{JOB}/reads?{query}")
        self.assertEqual(got, status, answer)
        return answer

    def test_the_lines_of_the_days_between_the_edges(self):
        answer = self.told(f"edges={self.edges}")
        self.assertEqual(answer, self.store.reads.asked("acme", [MIDNIGHT, MIDNIGHT + DAY]))
        self.assertEqual([line["what"] for line in answer["days"][0]["lines"]],
                         ["words", "search"])
        self.assertEqual(self.told(f"edges={MIDNIGHT - DAY},{MIDNIGHT}")["days"], [])

    def test_only_what_was_read_of_a_time(self):
        for first, last, met in ((T0, T0 + 1, ["search"]), (T0 - DAY, T0 - DAY + 1, ["words"]),
                                 (T0 - DAY, T0 + 1, ["words", "search"]), (0, 1, [])):
            days = self.told(f"edges={self.edges}&first={first}&last={last}")["days"]
            self.assertEqual([line["what"] for day in days for line in day["lines"]], met)

    def test_a_question_that_cannot_be_read_is_refused(self):
        for query in ("", "edges=", "edges=5", "edges=5,5", "edges=6,5", "edges=a,b",
                      *(f"edges={self.edges}&{of}" for of in (
                          "first=5", "last=5", "first=5&last=5", "first=6&last=5", "first=a&last=9",
                          "first=&last=", "first=&last=9", "first=1.5&last=9", "first=-1&last=9"))):
            with self.subTest(query=query):
                self.assertEqual(self.told(query, 400)["error"], "bad_query")
        self.assertEqual(self.ask("/v1/owner/jobs/globex/reads?edges=5,6")[1]["error"], "no_job")
        self.assertEqual(self.ask(f"{JOB}/reads?edges=5,6", token="x")[0], 401)

    def cleared(self, body=None, status=200, job="acme", method="POST"):
        connection = http.client.HTTPConnection(*self.address, timeout=60)
        self.addCleanup(connection.close)
        connection.request(method, f"/v1/owner/jobs/{job}/reads/clear", json.dumps(body or {}),
                           {"Authorization": f"Bearer {OWNER}"})
        response = connection.getresponse()
        self.assertEqual(response.status, status)
        return json.loads(response.read())

    def test_the_list_is_cleared(self):
        self.assertEqual(self.cleared({"job": "acme"}, 400)["error"], "bad_request")
        self.assertEqual(self.cleared(job="globex", status=404)["error"], "no_job")
        self.assertEqual(self.cleared(method="GET", status=404)["error"], "not_found")
        self.assertEqual(self.cleared(), {"cleared": 2})
        self.assertEqual(self.told(f"edges={self.edges}"),
                         {"since": None, "agents": [], "days": []})
        [line, _] = self.store.changes.listed("acme")
        self.assertEqual((line["way"], line["what"], line["name"]),
                         ("program", "reads_cleared", "2"))
        self.assertEqual(self.cleared(), {"cleared": 0})


class BesideTheServer(Running):
    """The thread as `run.serve` starts and ends it."""

    def lines(self):
        store = app.Store(self.dirs.data / "server.db")
        try:
            return [row["agent"] for row in store._all("SELECT agent FROM reads ORDER BY number")]
        finally:
            store.close()

    def test_the_server_writes_what_was_left_until_it_ends(self):
        kept = []

        class Kept(reads.Reads):
            def __init__(self, store):
                super().__init__(store)
                kept.append(self)

            def run(self, stop, *more):
                super().run(stop, 0.01)
                self.leave("acme", "the last", "notes", None, None, None)

        with mock.patch.object(reads, "Reads", Kept):
            stop, server = self.serve()
            kept[-1].leave("acme", "the first", "notes", None, None, None)
            before = {thread.name for thread in threading.enumerate()}
            stop.set()
            server.join(60)
        self.assertFalse(server.is_alive())
        self.assertIn("jobos-reads", before)
        self.assertEqual(self.lines(), ["the first", "the last"])


if __name__ == "__main__":
    unittest.main()
