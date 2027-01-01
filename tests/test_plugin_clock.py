"""The agent's tools by the clock of a job: what each of them takes and gives beside a server whose
job has a time zone, one whose job has none, one that does not know the rules of the zone, and one
from before a job had a clock.

The job's clock and this computer's are made up (`tests/clock_case.py`), and it is another day by
the one than by the other, so a time by the wrong one is seen. What the plugin asks the system for
is replaced, and no variable of the environment is set."""

import io
import json
import unittest
from datetime import date, timedelta
from unittest import mock

from jobos import hermes_plugin
from jobos.hermes_plugin import schemas, words, work
from jobos.hermes_plugin.outcomes import OVER
from jobos.server import clock as server_clock
from jobos.server import digest, text_search
from tests.clock_case import CASES, NOBODYS_ZONE, signed
from tests.test_hermes_plugin import EVERY_TOOL, NO_ZONE, OLDER
from tests.test_hermes_plugin_answers import (CLIENTS, DELETED, JOB, LAPTOP, MEETING, NO_JOB,
                                              NOT_THERE, NOTE, NOTHING, TOWER, Beside, BothWays,
                                              refusal)
from tests.test_hermes_plugin_evening_screens import worked
from tests.test_hermes_plugin_words import BesideTheServer, Noting
from tests.test_hermes_plugin_words_activity import TEXT, told
from tests.test_hermes_plugin_words_note import computer
from tests.test_hermes_plugin_words_said import answered, talk
from tests.test_hermes_plugin_words_search import found, place
from tests.test_mcp_tools import registered
from tests.test_plugin_clock_rules import (BACK, CASE, DAY, HOUR, ISO, MINUTE, SECOND, answer, own,
                                           wall)
from tests.text_search_case import FAILED, P, WAITS
from tests.text_search_case import Case as Records

CLOCK = JOB + "/clock"
JOBS, OWN = BACK, CASE["west of UTC, back at 2:00"]
"""The clock of the job and that of this computer."""

NOW, AHEAD = JOBS.ends + HOUR + 0.25, 7
"""By the clock of the job it is one in the morning, and by this computer's the evening before. This
computer's time is a few seconds ahead of the server's."""

AT = JOBS.change + 7 * HOUR + 17 * MINUTE + 5
"""17 minutes past ten by the job's clock, on the day before."""

TASK = {"id": 12, "state": "yours", "why": "", "who": "you", "whom": "", "title": "Ben Sample",
        "author": "Ben Sample", "message": f"{AT}000", "text": "Does QF hold?", "what": "",
        "missing": "", "to_do": "", "by": None, "draft": None,
        "own": {"sent": 1000 * (AT + 60), "text": "I'll look."}}
"""What the server's list says of a task, as far as the tool reads it."""

WEEKDAY = "%A %Y-%m-%d %H:%M"
"""How the time of a message is written."""

TWICE = JOBS.change - 30 * MINUTE, JOBS.change + 30 * MINUTE
"""The two moments at which the job's clock shows half past two on that day."""

BY_THE_JOBS = f"the job's clock, {NOBODYS_ZONE}"
RULES = f"this computer's clock: the JobOS server does not know the rules of {NOBODYS_ZONE}"


def zone_of(case, now=NOW):
    """What the server answers of a job whose time zone has the clock of a case."""
    return 200, answer((case.begins - 90 * DAY, case.before), (case.change, case.after), now=now)


SERVERS = ((zone_of(JOBS), BY_THE_JOBS, JOBS, NOW),
           ((200, answer(zone=None, known=False, now=NOW)), NO_ZONE, OWN, NOW),
           ((200, answer(known=False, now=NOW)), RULES, OWN, NOW),
           (refusal(404, "not_found", "there is nothing at this address"), OLDER, OWN,
            NOW + AHEAD))
"""What each of the four servers answers about the clock, what a tool then says in `clock`, and the
clock and the time now by which it goes."""


def shown(case, moment, form=ISO):
    """A moment as the clock of a case shows it, without the offset that stands behind one that
    comes twice."""
    return case.written(int(moment), form).removesuffix(signed(case.offset(moment)))


def of_day(case, day):
    """The query for a day by the clock of a case: from its first second to that of the next."""
    begins, ends = ((case.begins, case.ends) if day == case.day else
                    (wall(day) - case.offset(wall(day)) + add for add in (0, DAY)))
    return {"start": [str(begins)], "end": [str(ends)]}


def read_week(case, day):
    """A week of a calendar with one meeting on this day, as the server gives it and as the tools
    tell it."""
    meeting = {"title": "A meeting", "start": AT, "end": AT + HOUR}
    [begins], [ends] = of_day(case, day).values()
    gives = {"days": [{"day": day, "seen": [[int(begins), int(ends)]], "picture": AT, "all_day": [],
                       "meetings": [meeting | {"picture": AT}], "left_out": []}],
             "week": day, "state": "read", "picture": AT, "read_at": AT, "client": "c_1",
             "zone": None, "moved": False, "left_out": [],
             "failed": {"picture": AT + HOUR, "tried_at": AT + HOUR, "reason": "It is a month."}}
    told = {"title": "A meeting", "begin": shown(case, AT), "end": shown(case, AT + HOUR)}
    return gives, meeting, told, {
        "from": day, "to": day, "state": "read", "as_of": shown(case, AT), "days": [{
            "day": day, "weekday": f"{date.fromisoformat(day):%A}", "seen": "the whole day",
            "meetings": [told]}],
        "failed": {"at": shown(case, AT + HOUR), "why": "It is a month."}}


def each_tool(case, now):
    """For each tool its arguments, what the server answers, what it is asked with a time in it, and
    what the tool answers beside `clock`, all by the clock of a case at the moment `now`."""
    def at(moment):
        return shown(case, moment)

    today = shown(case, now, "%Y-%m-%d")
    clients = {CLIENTS: (200, {"clients": [LAPTOP | {"seen_at": NOW - 40}]})}
    meeting = MEETING | {"start": AT, "end": AT + 1800}
    fact, day = NOTE | {"changed": AT + 0.5}, NOTE | {"kind": "day", "day": today, "changed": NOW}
    days = {"today": today, "job": "acme", "from_day": today, "to_day": today}
    week, meeting_read, meeting_told, week_told = read_week(case, today)
    between = {"from": at(AT), "to": at(AT + HOUR)}
    asked = {"start": [str(AT)], "end": [str(AT + HOUR)]}
    listed = (f"{date.fromisoformat(today):%A %Y-%m-%d}, acme: 1 h without a name.\n\n"
              f"  {shown(case, AT, '%H:%M')} to {shown(case, AT + HOUR, '%H:%M')}  "
              "ledger.csv - Table\n\nNobody has named this day yet.")
    return {
        "jobos_computers": (
            {}, clients | {"/v1/owner/jobs": (200, {"jobs": [{"slug": "acme"}]})}, {},
            {"job": "acme", "computers": [{
                "name": "laptop", "id": "c_1", "system": None, "last_report": at(NOW - 40),
                "seconds_since_report": int(now - NOW) + 40, "state": None,
                "waiting_to_be_sent": None}]}),
        "jobos_timeline": (
            {}, clients | {JOB + "/timeline": (200, {"stretches": [
                {"client": "c_1", "start": AT, "end": AT + HOUR},
                {"client": "c_1", "start": int(NOW) - HOUR, "end": int(NOW) + 300}]})},
            {"timeline": of_day(case, today)},
            days | {"stretches": [
                {"computer": "laptop", "from": at(AT), "to": at(AT + HOUR), "minutes": 60},
                {"computer": "laptop", "from": at(NOW - HOUR), "to": at(now), "minutes": 60}]}),
        "jobos_activity": (
            between, clients | {JOB + "/activity": told(now=int(NOW))},
            {"activity": asked | {"offset": [str(case.offset(AT) // 60)]}},
            {"job": "acme", **between, "now": at(NOW), "text": TEXT, "note": None}),
        "jobos_search": (
            {"words": "qf"} | between, clients | {JOB + "/search": found(place(
                at=AT + 0.204, moment=f"{AT}.204", to=AT + 4.75, **{"from": AT - 60.5}))},
            {"search": asked | {"words": ["qf"]}},
            {"job": "acme", "next": None, "note": words.THE_REST, "places": [{
                "computer": "laptop", "from": at(AT - 61), "to": at(AT + 4),
                "at": at(AT) + ".204", "title": "ledger.csv - Table", "more_lines": 2,
                "lines": place()["lines"]}]}),
        "jobos_screen": (
            {"at": at(AT)}, clients | {JOB + "/frame": (200, b"a picture")},
            {"frame": {"at": [str(AT)]}},
            {"path": mock.ANY, "at": at(AT), "note": mock.ANY}),
        "jobos_meetings": (
            {}, clients | {JOB + "/meetings": (200, {"meetings": [meeting]})},
            {"meetings": of_day(case, today) | {"open": ["1"]}},
            days | {"meetings": [{"id": "m", "computer": "laptop", "from": at(AT - AT % 60),
                                  "to": at(AT + 1800), "minutes": 30, "transcript": "ready"}]}),
        "jobos_said": (
            {"words": "qf"} | between, clients | {JOB + "/said": answered(talk(
                meeting="m", to=AT + 63.0, more_turns=0, turns=[
                    {"start": AT + 60.5, "end": AT + 63.0, "side": "them", "text": "QF holds."}],
                **{"from": AT + 60.5}))},
            {"said": asked | {"words": ["qf"]}},
            {"job": "acme", "next": None, "note": None, "places": [{
                "computer": "laptop", "meeting": "m", "from": at(AT + 60), "to": at(AT + 63),
                "turns": [f"{shown(case, AT + 60, SECOND)} them: QF holds."], "more_turns": 0}]}),
        "jobos_transcript": (
            {"meeting": "m"}, clients | {JOB + "/meetings/m": (200, {"meeting": meeting, "turns": [
                {"start": AT + 60.5, "end": AT + 63, "side": "them", "text": "It holds."}]})}, {},
            {"meeting": "m", "computer": "laptop", "from": at(AT - AT % 60), "to": at(AT + 1800),
             "part": 1, "parts": 1, "text": f"{shown(case, AT + 60, SECOND)} them: It holds.",
             "note": mock.ANY}),
        "jobos_recall": (
            {}, {JOB + "/notes": (200, {"notes": [fact], "more": False}),
                 JOB + "/notes/n": (200, {"note": fact})}, {},
            {"job": "acme", "note": mock.ANY, "notes": [{
                "id": "n", "kind": "fact", "title": "A fact", "changed": at(AT), "characters": 9,
                "text": "It holds."}]}),
        "jobos_remember": (
            {"kind": "day", "title": "A fact", "text": "It holds."},
            {("POST", JOB + "/notes"): (201, {"note": day, "replaced": False})},
            {"written": {"kind": "day", "title": "A fact", "text": "It holds.", "day": today}},
            {"id": "n", "kind": "day", "title": "A fact", "changed": at(NOW), "characters": 9,
             "replaced": False, "day": today}),
        "jobos_add_statements": (
            {"day": "today", "statements": [{"kind": "fact", "text": "It holds."}]},
            {("POST", JOB + "/statements"): (200, {"answers": [{"written": {"id": "s_1"}}]})},
            {"written": {"writer": "unattended", "day": today,
                         "statements": [{"kind": "fact", "text": "It holds."}]}},
            {"job": "acme", "day": today, "added": 1, "answers": ["s_1"], "note": mock.ANY}),
        "jobos_work": (
            {}, clients | {JOB + "/work": worked(today, AT, AT + HOUR)}, {"work": {"day": [today]}},
            {"today": today, "job": "acme", "day": today, "note": None, "list": listed}),
        "jobos_name_work": (
            {"day": today}, clients | {
                JOB + "/work": worked(today, AT, AT + HOUR), ("POST", JOB + "/work/names"): (
                    200, {"names": [], "day": worked(today, AT, AT + HOUR)[1]})},
            {"work": {"day": [today]},
             "written": {"writer": "unattended", "day": today, "names": [], "left": []}},
            {"today": today, "job": "acme", "day": today, "named": [], "refused": [],
             "list": listed}),
        "jobos_tasks": (
            {}, {JOB + "/tasks": (200, {"tasks": [TASK], "aside": {}, "last": NOW,
                                        "as": "chat"})},
            {"tasks": {"state": ["open"], "as": ["chat"]}},
            {"today": today, "job": "acme", "tasks": [{
                "task": 12, "from": "Ben Sample", "sent": shown(case, AT, WEEKDAY),
                "asks": "Does QF hold?", "state": "the person's to do", "wrote": {
                    "sent": shown(case, AT + 60, WEEKDAY), "text": "I'll look."}}],
             "note": f"The chats were last read on {shown(case, NOW, WEEKDAY)}."}),
        "jobos_settle": (
            {"tasks": [12], "outcome": "to_do", "to_do": "count again",
             "rests_on": [{"from": "screen", "at": at(AT) + ".204", "quote": "Shelf 4 of 12"}]},
            {("POST", JOB + "/tasks/settle"): (200, {"stored": [12], "left": [], "comes": None})},
            {"written": {"tasks": [12], "outcome": "to_do", "to_do": "count again",
                         "writer": "unattended", "rests_on": [
                             {"from": "screen", "at": f"{AT}.204", "quote": "Shelf 4 of 12"}]}},
            {"today": today, "job": "acme", "stored": [12], "left": []}),
        "jobos_calendar": (
            {"week": today}, {JOB + "/calendar": (200, {
                "now": NOW, "week": week, "coming": [meeting_read | {"picture": AT}]})},
            {"calendar": {"week": [today]}},
            {"today": today, "job": "acme", "now": at(NOW), "week": week_told,
             "coming": [meeting_told | {"as_of": at(AT)}]}),
        "jobos_keep_week": (
            {"moment": at(AT) + ".204", "days": [today], "from": "08:00", "to": "20:00"},
            {("POST", JOB + "/calendar"): (200, {"week": week})},
            {"written": {"moment": AT + 0.204, "days": [today], "from": "08:00", "to": "20:00"}},
            {"today": today, "job": "acme", "week": week_told}),
        "jobos_outcome": (
            {"turn": 3, "outcome": "done", "what": "Counted them again.",
             "rests_on": [{"from": "screen", "at": at(AT) + ".204", "quote": "Shelf 4 of 12"}]},
            {("POST", JOB + "/autopilot/outcome"): (200, {"stored": "done", "turn": 3})},
            {"written": {"turn": 3, "outcome": "done", "what": "Counted them again.",
                         "chat": "s1", "rests_on": [
                             {"from": "screen", "at": f"{AT}.204", "quote": "Shelf 4 of 12"}]}},
            {"today": today, "job": "acme", "stored": "done", "turn": 3, "note": OVER})}


class Clocks(Noting, Beside):
    """The tools beside a stand-in for the server, whose job goes by the clock `JOBS`, on a computer
    that goes by the clock `OWN`. `written` has what the server was sent as JSON."""

    def setUp(self):
        super().setUp()
        self.written, reply = [], self.listener.reply

        def noting(handler, method):
            body = handler.rfile.read(int(handler.headers.get("Content-Length") or 0))
            self.written += [json.loads(body)] if body else []
            kept, handler.rfile = handler.rfile, io.BytesIO(body)
            reply(handler, method)
            handler.rfile = kept

        self.listener.reply = noting
        self.answers = {CLOCK: zone_of(JOBS), CLIENTS: (200, {"clients": [LAPTOP]})}
        patch = own(OWN.offset, now=NOW + AHEAD)
        patch.start()
        self.addCleanup(patch.stop)

    def anew(self, answers):
        """Forget what was asked, and have the server answer this beside what it answers. Nor does
        the plugin know any more what it has listed of a day."""
        work.LISTED.clear()
        self.answers = {CLOCK: self.answers[CLOCK]} | answers
        del self.queries[:], self.written[:]


class EachTool(Clocks):
    def test_it_takes_and_gives_every_time_by_the_clock_that_it_names(self):
        for about, said, case, now in SERVERS:
            for name, (args, answers, asked, expected) in each_tool(case, now).items():
                with self.subTest(clock=said, tool=name):
                    self.anew(answers | {CLOCK: about})
                    self.assertEqual(self.by_the_plugin(name, args), expected | {"clock": said})
                    self.assertEqual(
                        {what: self.written if what == "written" else self.asked(what)
                         for what in asked}, {what: [query] for what, query in asked.items()})
                    self.assertEqual(self.asked("clock"), [{}], "the clock is asked for once")

    def test_these_are_all_the_tools_there_are(self):
        self.assertEqual(set(each_tool(JOBS, NOW)),
                         {schema["name"] for schema, _ in hermes_plugin.TOOLS})

    def test_a_time_with_an_offset_of_its_own_is_read_by_it_and_told_by_the_clock(self):
        self.anew({JOB + "/frame": NOTHING})
        for text in (OWN.written(AT, ISO), OWN.written(AT, "%Y-%m-%d %H:%M:%S "),
                     shown(CASE["none"], AT) + "Z"):
            with self.subTest(text=text):
                self.assertEqual(self.by_the_plugin("jobos_screen", {"at": text}), {
                    "recorded": False, "at": shown(JOBS, AT), "clock": BY_THE_JOBS,
                    "note": NOTHING[1]["message"]})
                self.assertEqual(self.asked("frame")[-1], {"at": [str(AT)]})

    def test_a_day_that_is_given_is_one_of_the_clocks(self):
        """Also the 25 hours of the day on which the clock is put back."""
        for case, about in ((JOBS, zone_of(JOBS)),
                            (OWN, (200, answer(zone=None, known=False, now=NOW)))):
            for name, what, more in (("jobos_timeline", "stretches", {}),
                                     ("jobos_meetings", "meetings", {"open": ["1"]})):
                self.anew({CLOCK: about, f"{JOB}/{name.partition('_')[2]}": (200, {what: []})})
                for day in (JOBS.day, OWN.day):
                    with self.subTest(clock=case.name, tool=name, day=day):
                        del self.queries[:]
                        told_of = self.by_the_plugin(name, {"day": day, "days": 1})
                        self.assertEqual((told_of["from_day"], told_of["to_day"]), (day, day))
                        self.assertEqual(self.asked(name.partition("_")[2]),
                                         [of_day(case, day) | more])

    def test_the_newest_picture_is_looked_for_up_to_now_by_the_server(self):
        self.anew({JOB + "/segments": (200, {"segments": [{"client": "c_1", "start": AT}]}),
                   JOB + "/frame": (200, b"a picture")})
        given = self.by_the_plugin("jobos_screen", {})
        self.assertEqual((given["at"], given["clock"]), (shown(JOBS, AT), BY_THE_JOBS))
        self.assertEqual(self.asked("segments"),
                         [{"track": ["v"], "start": [str(int(NOW) - 2 * DAY)]}])

    def test_the_zone_that_was_changed_during_a_session_holds_from_the_next_call_on(self):
        self.anew({JOB + "/frame": NOTHING})
        screen = registered(self.settings)["jobos_screen"][2]       # one session of an agent
        for about, said, case, _ in (SERVERS[1], SERVERS[0],
                                     (zone_of(CASE["forward at 2:00"]), BY_THE_JOBS,
                                      CASE["forward at 2:00"], NOW), SERVERS[2], SERVERS[0]):
            with self.subTest(clock=said, case=case.name):
                self.answers[CLOCK] = about
                given = json.loads(screen({"at": shown(case, AT)}))
                self.assertEqual((given["at"], given["clock"]), (shown(case, AT), said))
                self.assertEqual(self.asked("frame")[-1], {"at": [str(AT)]})

    def test_the_record_of_the_day_has_the_date_of_the_jobs_clock_on_both_sides_of_its_midnight(
            self):
        following = (date.fromisoformat(JOBS.day) + timedelta(days=1)).isoformat()
        for now, day in ((JOBS.ends - 0.25, JOBS.day), (JOBS.ends, following)):
            with self.subTest(day=day):
                self.anew({CLOCK: zone_of(JOBS, now), ("POST", JOB + "/notes"): (
                    201, {"note": NOTE | {"kind": "day", "day": day}, "replaced": False})})
                given = self.by_the_plugin("jobos_remember", {
                    "kind": "day", "title": "The day", "text": "It was recorded."})
                self.assertEqual((given["day"], given["clock"]), (day, BY_THE_JOBS))
                [note] = self.written
                self.assertEqual(note["day"], day)
        self.assertEqual(shown(OWN, JOBS.ends, "%Y-%m-%d"), JOBS.day)

    def test_a_note_that_was_changed_in_the_place_of_another_says_when(self):
        """`jobos_recall` with `id`, and `jobos_remember` of a fact."""
        note = NOTE | {"changed": AT + 0.5}
        self.anew({JOB + "/notes/n": (200, {"note": note}),
                   ("POST", JOB + "/notes"): (200, {"note": note, "replaced": True})})
        for name, args in (("jobos_recall", {"id": "n"}), ("jobos_remember", {
                "kind": "fact", "title": "A fact", "text": "It holds.", "id": "n"})):
            with self.subTest(tool=name):
                given = self.by_the_plugin(name, args)
                self.assertEqual((given["changed"], given["clock"]), (shown(JOBS, AT), BY_THE_JOBS))


class TheHourThatComesTwice(Clocks):
    def test_a_turn_in_the_hour_that_comes_twice_has_its_offset(self):
        first, second = TWICE
        meeting = MEETING | {"start": first - HOUR, "end": second + HOUR}
        self.anew({JOB + "/meetings/m": (200, {"meeting": meeting, "turns": [
            {"start": moment, "end": moment + 2, "side": "me", "text": "One."}
            for moment in (first - HOUR, first, second, second + HOUR)]})})
        given = self.by_the_plugin("jobos_transcript", {"meeting": "m"})
        self.assertEqual(given["text"].split("\n"), [
            f"{shown(JOBS, first - HOUR, SECOND)} me: One.",
            f"{JOBS.written(first, SECOND + ' ')} me: One.",
            f"{JOBS.written(second, SECOND + ' ')} me: One.",
            f"{shown(JOBS, second + HOUR, SECOND)} me: One."])

    def test_every_tool_tells_a_time_in_it_with_its_offset(self):
        for moment in TWICE:
            at = JOBS.written(moment, ISO)
            meeting = MEETING | {"start": moment, "end": moment}
            note = NOTE | {"changed": moment + 0.5}
            self.anew({
                "/v1/owner/jobs": (200, {"jobs": [{"slug": "acme"}]}),
                CLIENTS: (200, {"clients": [LAPTOP | {"seen_at": moment}]}),
                JOB + "/timeline": (200, {"stretches": [
                    {"client": "c_1", "start": moment, "end": moment}]}),
                JOB + "/activity": told(now=moment),
                JOB + "/search": found(place(moment=f"{moment}.204", to=moment,
                                             **{"from": moment})),
                JOB + "/frame": (200, b"a picture"),
                JOB + "/meetings": (200, {"meetings": [meeting]}),
                JOB + "/said": answered(talk(to=moment, **{"from": moment})),
                JOB + "/meetings/m": (200, {"meeting": meeting, "turns": []}),
                ("GET", JOB + "/notes"): (200, {"notes": [note], "more": False}),
                JOB + "/notes/n": (200, {"note": note}),
                ("POST", JOB + "/notes"): (201, {"note": note, "replaced": False})})
            more = {"jobos_activity": {"from": at, "to": JOBS.written(moment + 60, ISO)},
                    "jobos_screen": {"at": at}}
            for name, args in EVERY_TOOL:
                if name in ("jobos_add_statements", "jobos_settle", "jobos_outcome", "jobos_work",
                            "jobos_name_work", "jobos_tasks", "jobos_calendar",
                            "jobos_keep_week"):
                    # The first three answer with a day and with no time. The next two write their
                    # times into a text, which `tests/test_work_plugin.py` holds, and the sixth
                    # with the day of the week. The last two have them within a week, which the
                    # test after the next has.
                    continue
                with self.subTest(tool=name, at=at):
                    given = self.by_the_plugin(name, more.get(name, args))
                    [[one], *_] = [given[key] for key in ("computers", "stretches", "places",
                                                          "meetings", "notes") if key in given
                                   ] or [[given]]
                    times = {key: one[key] for key in ("last_report", "from", "to", "at", "now",
                                                       "changed") if key in one}
                    exact = at[:-6] + ".204" + at[-6:]
                    self.assertEqual(times, {
                        key: exact if (name, key) == ("jobos_search", "at") else
                        more[name]["to"] if (name, key) == ("jobos_activity", "to") else at
                        for key in times})
                    self.assertTrue(times)

    def test_a_message_in_it_has_its_offset(self):
        first, second = TWICE
        task = TASK | {"message": f"{first}000", "own": {"sent": 1000 * second, "text": "Yes."}}
        self.anew({JOB + "/tasks": (200, {"tasks": [task], "aside": {}, "last": NOW,
                                          "as": "chat"})})
        [one] = self.by_the_plugin("jobos_tasks", {})["tasks"]
        self.assertEqual([one["sent"], one["wrote"]["sent"]],
                         [JOBS.written(moment, WEEKDAY + " ") for moment in TWICE])

    def test_a_meeting_in_it_has_its_offset(self):
        first, second = TWICE
        week, meeting, *_ = read_week(JOBS, JOBS.day)
        meeting |= {"start": first, "end": second, "picture": first}
        week["days"][0]["meetings"], week["picture"] = [meeting], second
        self.anew({("GET", JOB + "/calendar"): (200, {"now": first, "coming": [meeting],
                                                      "week": week}),
                   ("POST", JOB + "/calendar"): (200, {"week": week})})
        begin, end = (JOBS.written(moment, ISO) for moment in TWICE)
        told = {"title": "A meeting", "begin": begin, "end": end}
        given = self.by_the_plugin("jobos_calendar", {})
        self.assertEqual((given["now"], given["coming"]), (begin, [told | {"as_of": begin}]))
        for given in (given, self.by_the_plugin("jobos_keep_week", {"moment": end})):
            self.assertEqual((given["week"]["as_of"], given["week"]["days"][0]["meetings"]),
                             (end, [told]))
        self.assertEqual(self.written, [{"moment": second}])

    def test_an_argument_in_it_is_refused_without_its_offset_and_with_both_ways_to_write_it(self):
        time, day = shown(JOBS, TWICE[0], "%H:%M"), JOBS.day
        ways = [JOBS.written(moment, "%Y-%m-%dT%H:%M") for moment in TWICE]
        for name, argument, more in (
                ("jobos_screen", "at", {}), ("jobos_search", "from", {"words": "qf"}),
                ("jobos_search", "to", {"words": "qf"}), ("jobos_said", "from", {"words": "qf"}),
                ("jobos_said", "to", {"words": "qf"}), ("jobos_activity", "from", {}),
                ("jobos_keep_week", "moment", {}),
                ("jobos_activity", "to", {"from": shown(JOBS, TWICE[0] - DAY / 2)})):
            for text in (f"{day}T{time}", f" {day} {time}:00 "):
                with self.subTest(tool=name, argument=argument, text=text):
                    self.anew({})
                    given = self.by_the_plugin(name, {argument: text} | more)
                    given.pop("today", None)        # the tools of a day have it as well
                    self.assertEqual(given, {
                        "error": f"`{argument}` is {text!r}, and {time} comes twice on {day} by "
                                 f"acme's clock: write {ways[0]} for the first or {ways[1]} for "
                                 "the second.",
                        "clock": BY_THE_JOBS})
                    self.assertEqual([self.asked(what) for what in (
                        "frame", "search", "said", "activity", "calendar")], [[], [], [], [], []])

    def test_each_of_the_two_ways_leads_to_its_moment(self):
        self.anew({JOB + "/frame": (200, b"a picture")})
        for moment in TWICE:
            for form in ("%Y-%m-%dT%H:%M", ISO, "%Y-%m-%d %H:%M:%S "):
                with self.subTest(form=form):
                    given = self.by_the_plugin("jobos_screen", {"at": JOBS.written(moment, form)})
                    self.assertEqual(given["at"], JOBS.written(moment, ISO))
                    self.assertEqual(self.asked("frame")[-1], {"at": [str(moment)]})

    def test_the_moment_of_a_place_leads_jobos_screen_to_its_picture_on_every_clock(self):
        """From half an hour before the time that comes twice to half an hour after it."""
        for case in CASES:
            if case.change is None:
                continue
            around = abs(case.after - case.before) + 30 * MINUTE
            for moment in range(case.change - around, case.change + around + 1, 15 * MINUTE):
                with self.subTest(case=case.name, moment=moment - case.change):
                    self.anew({CLOCK: zone_of(case), JOB + "/frame": (200, b"a picture"),
                               JOB + "/search": found(place(moment=f"{moment}.204"))})
                    [one] = self.by_the_plugin("jobos_search", {"words": "qf"})["places"]
                    self.by_the_plugin("jobos_screen", {"at": one["at"]})
                    self.assertEqual(self.asked("frame"), [{"at": [f"{moment}.204"]}])


class Refused(Clocks):
    def test_a_stretch_that_has_not_begun_is_refused_with_what_the_jobs_clock_reads(self):
        for about, said, case, now in SERVERS:
            with self.subTest(clock=said):
                self.anew({CLOCK: about})
                reads, begins = shown(case, now), shown(case, now + 60)
                whose = "acme's clock" if case is JOBS else "this computer's clock"
                self.assertEqual(self.by_the_plugin("jobos_activity", {"from": begins}), {
                    "error": f"`from` is {begins!r}, and {whose} reads {reads}: give a moment that "
                             "lies before that.", "now": reads, "clock": said})

    def test_two_moments_in_the_wrong_order_are_refused_by_the_clock(self):
        """One of the two can have an offset of its own."""
        begins, ends = shown(JOBS, AT), JOBS.written(AT - 60, ISO)
        for name, more in (("jobos_activity", {}), ("jobos_search", {"words": "qf"}),
                           ("jobos_said", {"words": "qf"})):
            with self.subTest(tool=name):
                self.assertEqual(self.by_the_plugin(name, {"from": begins, "to": ends} | more), {
                    "error": f"`from` is {begins!r} and `to` is {ends!r}: the first has to be the "
                             "earlier one.", "clock": BY_THE_JOBS})

    def test_a_tool_that_cannot_know_the_clock_has_failed_and_has_done_nothing(self):
        """It goes by no other clock in its place, and it writes no note, which a model would write
        again after a failure."""
        for status, code, more in ((500, "server", {"failed": True}), (400, "bad_query", {})):
            for name, (args, by_the_server, _, _) in each_tool(JOBS, NOW).items():
                with self.subTest(tool=name, code=code):
                    self.anew(by_the_server | {CLOCK: refusal(status, code, "it cannot be read")})
                    self.assertEqual(self.by_the_plugin(name, args),
                                     {"error": "it cannot be read", "code": code} | more)
                    self.assertEqual(self.written, [])

    def test_where_no_time_is_told_the_clock_is_not_asked_for(self):
        self.anew({"/v1/owner/jobs": (200, {"jobs": [{"slug": "acme"}]}),
                   JOB + "/notes": (200, {"notes": [], "more": False})})
        self.assertEqual(self.by_the_plugin("jobos_computers", {}),
                         {"job": "acme", "computers": []})
        self.assertEqual(self.by_the_plugin("jobos_recall", {}), {
            "job": "acme", "notes": [], "note": "This job has no notes that match what was asked."})
        self.assertEqual(self.asked("clock"), [])

    def test_of_a_job_that_is_not_there_every_tool_says_so(self):
        """The clock is the first thing that most of them ask for."""
        for name, args in EVERY_TOOL[1:]:       # `jobos_computers` looks for the job by itself
            with self.subTest(tool=name):
                self.anew({CLOCK: NO_JOB, "meetings": NO_JOB, "notes": NO_JOB})
                self.assertEqual(self.by_the_plugin(name, args),
                                 {"error": NOT_THERE, "code": "no_job", "failed": True})


class ByMcp(BothWays):
    def test_jobos_mcp_goes_by_the_same_clock(self):
        for name, (args, answers, _, expected) in each_tool(JOBS, NOW).items():
            if name in ("jobos_work", *hermes_plugin.ALONE):
                continue    # over MCP the day can be named (`tests/test_work_plugin.py`, `ByMcp`)
            with self.subTest(tool=name):
                if name == "jobos_screen":      # `jobos mcp` gives a picture itself
                    answers = {JOB + "/frame": NOTHING}
                    expected = {"recorded": False, "at": expected["at"], "note": mock.ANY}
                self.answers = answers | {CLOCK: zone_of(JOBS)}
                by_the_plugin, by_mcp, marked = self.ask(name, args)
                self.assertEqual(by_mcp, expected | {"clock": BY_THE_JOBS})
                self.assertEqual((by_the_plugin, marked), (by_mcp, False))


class WhatAModelReads(unittest.TestCase):
    PHRASE = "by the clock that the answer names"
    SAID = {"jobos_timeline": ["the tool"], "jobos_meetings": ["the tool"],
            "jobos_transcript": ["the tool"], "jobos_activity": ["from"],
            "jobos_search": ["from"], "jobos_said": ["from"], "jobos_screen": ["at"]}
    """The descriptions of a tool, its own and that of an argument, that speak of a time."""

    def test_every_description_that_speaks_of_a_time_says_by_whose_clock_it_is(self):
        for schema, _ in hermes_plugin.TOOLS:
            texts = {"the tool": schema["description"]} | {
                name: argument.get("description", "")
                for name, argument in schema["parameters"]["properties"].items()}
            with self.subTest(tool=schema["name"]):
                self.assertEqual([name for name, text in texts.items() if self.PHRASE in text],
                                 self.SAID.get(schema["name"], []))
                self.assertNotRegex(" ".join(texts.values()), "(?i)local time|computer's clock")

    def test_the_most_that_a_stretch_can_have_is_said_for_one_with_a_change_too(self):
        self.assertIn("The text is never longer than 12,000 characters, or twice that where the "
                      "clock was changed in the stretch: ", schemas.ACTIVITY["description"])
        self.assertEqual(digest.ROOM, 12_000)


CHANGED = [case for case in CASES if case.change is not None]


class OverAChange(Clocks):
    """`jobos_activity` for a stretch in which the clock is put forward or back."""

    def setUp(self):
        super().setUp()
        self.texts = ["14:00:05  one", "15:00:05  two"]
        self.readings = [(computer(),), (computer(),)]
        self.listener.other = self.in_parts

    def in_parts(self, method, path):
        """What the server answers: for each part of the stretch a text of its own."""
        if path != JOB + "/activity":
            return self.answer(method, path)
        number = len(self.asked("activity")) - 1
        answered = self.readings[number]
        return answered if isinstance(answered[0], int) else told(
            self.texts[number], now=int(NOW), computers=answered)

    def over(self, case, begins, ends, **more):
        """Ask from so many seconds before the change to so many after it."""
        self.anew({CLOCK: zone_of(case, now=case.change + DAY), CLIENTS: (
            200, {"clients": [LAPTOP, TOWER]})})
        return self.by_the_plugin("jobos_activity", {
            "from": case.written(case.change - begins, ISO),
            "to": case.written(case.change + ends, ISO), **more})

    def test_it_is_asked_for_in_two_each_by_the_offset_of_its_time(self):
        for case in CHANGED:
            with self.subTest(case=case.name):
                given = self.over(case, 2 * HOUR, 3 * HOUR, computer="tower")
                self.assertNotIn("error", given)
                self.assertEqual(self.asked("activity"), [
                    {"start": [str(begins)], "end": [str(ends)], "offset": [str(offset // 60)],
                     "client": ["c_2"]}
                    for begins, ends, offset in (
                        (case.change - 2 * HOUR, case.change, case.before),
                        (case.change, case.change + 3 * HOUR, case.after))])
                self.assertEqual([path for path, _ in self.queries].count(CLOCK), 1)

    def test_the_two_texts_stand_under_each_other_with_the_change_between_them(self):
        for case in CHANGED:
            with self.subTest(case=case.name):
                after = case.written(case.change, ISO)
                if case.after > case.before:
                    after = after.removesuffix(signed(case.after))      # the clock shows it once
                self.assertEqual(self.over(case, HOUR, HOUR)["text"], "\n".join((
                    "14:00:05  one",
                    f"(the clock was changed here: the times above have the offset "
                    f"{signed(case.before)}, and those from {after} on have {signed(case.after)})",
                    "15:00:05  two")))

    def test_a_change_at_either_end_cuts_nothing(self):
        for begins, ends, offset in ((HOUR, 0, JOBS.before), (0, HOUR, JOBS.after),
                                     (-60, HOUR, JOBS.after), (HOUR, -60, JOBS.before)):
            with self.subTest(begins=begins, ends=ends):
                given = self.over(JOBS, begins, ends)
                self.assertEqual(given["text"], "14:00:05  one")
                self.assertEqual(self.asked("activity"), [{
                    "start": [str(JOBS.change - begins)], "end": [str(JOBS.change + ends)],
                    "offset": [str(offset // 60)]}])

    def test_the_last_part_of_a_second_before_or_after_it_is_a_part(self):
        self.over(JOBS, 0, 0, **{
            "from": JOBS.written(JOBS.change - 1, ISO + ".500"),
            "to": JOBS.written(JOBS.change, ISO + ".250")})
        self.assertEqual([(query["start"], query["end"]) for query in self.asked("activity")], [
            ([f"{JOBS.change - 1}.500"], [str(JOBS.change)]),
            ([str(JOBS.change)], [f"{JOBS.change}.250"])])

    def test_both_have_one_note(self):
        """A time that goes on over the change is one of its times."""
        change = JOBS.change
        self.readings = [
            (computer(unread=[[change - 900, change - 600], [change - 300, change]],
                      in_part=[[change - 300, change - 4]]),
             computer("c_2", unread=[[change - 60, change - 30]])),
            (computer(unread=[[change, change + 300]], in_part=[[change + 6, change + 60]]),
             computer("c_2"))]
        kinds = {"unread": "The words of these times of {} are not read: {}.",
                 "in_part": "The words of these times of {} are read in part: {}."}

        def span(*moments):
            return " to ".join(JOBS.written(moment, ISO) for moment in moments)

        self.assertEqual(self.over(JOBS, HOUR, HOUR)["note"].split("\n"), [
            kinds["unread"].format("'laptop'", ", ".join((span(change - 900, change - 600),
                                                          span(change - 300, change + 300)))),
            kinds["unread"].format("'tower'", span(change - 60, change - 30)),
            kinds["in_part"].format("'laptop'", span(change - 300, change + 60))])

    def test_without_a_change_the_times_are_told_as_the_server_gave_them(self):
        """Two times of a kind can lie close to each other, with a short one of another between."""
        self.readings = [(computer(unread=[[AT, AT + 60], [AT + 65, AT + 90]]),)]
        note = self.over(JOBS, -HOUR, 2 * HOUR)["note"]
        self.assertEqual(note.count(" to "), 2, note)

    def test_where_one_of_the_two_is_read_the_text_is_given(self):
        off = "Text recognition is turned off."
        nothing = computer(read=[], read_from=None, read_to=None)
        for first, second, refused in ((nothing, computer(), False), (computer(), nothing, False),
                                       (nothing, nothing, True)):
            with self.subTest(first=bool(first["read"]), second=bool(second["read"])):
                self.readings = [told(text, now=int(NOW), computers=(one,), sentence=off)
                                 for text, one in zip(self.texts, (first, second))]
                given = self.over(JOBS, HOUR, HOUR)
                self.assertEqual("error" in given, refused)
                self.assertIn(off, given["error" if refused else "note"])

    def test_where_the_second_cannot_be_told_there_is_no_half_answer(self):
        self.readings[1] = refusal(500, "server", "the records cannot be read")
        self.assertEqual(self.over(JOBS, HOUR, HOUR), {
            "error": "the records cannot be read", "code": "server", "failed": True})


class InTheRecords(Records):
    def test_two_readings_together_are_the_reading_of_the_whole(self):
        """Wherever the stretch is cut: what the server says of its parts comes to what it says of
        all of it."""
        laptop, begins = self.paired("laptop"), JOBS.change // P * P - 2 * P
        self.now = begins + DAY
        # The server takes two times of a kind for one that lie ten seconds apart, and not eleven.
        for number, (client, picture, apart) in enumerate((
                (None, "one", 10), (None, "two", 11), (None, "three", 3), (laptop, "one", 0),
                (None, WAITS, 10), (None, WAITS, 0), (None, FAILED, 0), (laptop, WAITS, 0),
                (None, "one", 0))):
            self.shown(begins + P * number, (0, picture), ended=begins + P * (number + 1) - apart,
                       client=client)
        self.shown(begins + 9 * P, (0, "one"), (10, WAITS), ended=begins + 10 * P)
        self.delete(begins + 8 * P, begins + 8 * P + 10)

        def reading(first, last):
            return text_search.reading(self.store, "acme", {}, first, last)

        first, last = begins + 20, begins + 11 * P
        whole = reading(first, last)
        self.assertTrue(all(any(one[name] for one in whole["computers"]) for name in words.LISTS))
        self.assertEqual(set(words.LISTS), {
            name for name, value in whole["computers"][0].items() if isinstance(value, list)})
        for cut in range(first + 1, last, 5):
            with self.subTest(cut=cut - begins):
                self.assertEqual(words._in_one([reading(first, cut), reading(cut, last)]), whole)


class BesideTheRealServer(BesideTheServer):
    """The job of the real listener has a zone, whose rules are those of a case."""

    def test_an_hour_that_comes_twice_is_told_twice_and_leads_to_each_of_its_pictures(self):
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        moments = [JOBS.change - HOUR // 2, JOBS.change + HOUR // 2]
        for number, moment in enumerate(moments):
            self.shown(moment, (0, [f"count-{number}.md - Notes", "The count began at eight."]),
                       ended=moment + 60)
        self.now = JOBS.change + 2 * HOUR
        time = f"{shown(JOBS, moments[0], SECOND)} to {shown(JOBS, moments[0] + 60, SECOND)}"
        with mock.patch.object(server_clock, "_rules", lambda name: JOBS.offset):
            given = self.tool("jobos_activity", minutes=240)
            places = self.tool("jobos_search", words="eight")["places"]
            seen = [self.tool("jobos_screen", at=one["at"], computer=one["computer"])
                    for one in reversed(places)]
            refused = self.tool("jobos_screen", at=shown(JOBS, moments[0]))
        self.assertEqual(given["clock"], "the job's clock, UTC")
        first, second = given["text"].split("(the clock was changed here: ")
        for number, text in enumerate((first, second)):
            self.assertEqual(text.count(f"\n{time}  count-{number}.md - Notes\n"), 1, text)
        self.assertEqual([one["at"] for one in reversed(places)],
                         [JOBS.written(moment, ISO + ".000") for moment in moments])
        self.assertEqual([one["at"] for one in seen], [one["at"] for one in reversed(places)])
        self.assertEqual([query["at"] for query in self.frames],
                         [[f"{moment}.000"] for moment in moments])
        self.assertIn(" comes twice on ", refused["error"])

    def test_a_moment_that_was_deleted_is_refused_with_whose_clock_it_is(self):
        """The sentence is the server's and names the clock of its own time. Beside it stands the
        moment that was asked for, by the clock that `clock` names."""
        del self.service.frame      # the stand-in: here the server itself answers
        self.shown(AT, (0, "The count began at eight."), ended=AT + 60)
        self.now = NOW
        self.delete(AT, AT + 60)
        in_utc = "2026-10-25 at 21:49 UTC"
        for zone, rules, case, when, said in (
                ("UTC", JOBS.offset, JOBS,
                 f"{shown(JOBS, NOW, '%Y-%m-%d at %H:%M')} (acme's clock, UTC)",
                 "the job's clock, UTC"),
                ("UTC", None, OWN, in_utc,
                 "this computer's clock: the JobOS server does not know the rules of UTC"),
                (None, None, OWN, in_utc, NO_ZONE)):
            self.store.job_settings.change("acme", {"zone": zone}, "command")
            with self.subTest(clock=said), own(OWN.offset, now=NOW), \
                    mock.patch.object(server_clock, "_rules", lambda name: rules):
                asked = CASE["none"].written(AT + 5, ISO)       # with an offset of its own
                self.assertEqual(self.tool("jobos_screen", at=asked), {
                    "error": DELETED + when, "code": "not_kept", "at": shown(case, AT + 5),
                    "clock": said})


if __name__ == "__main__":
    unittest.main()
