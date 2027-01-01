"""The time of a call as an agent is told of it: the one that the list of meetings has, and how many
minutes it went on for."""

import json
import unittest
from unittest import mock

from jobos import ring
from jobos.hermes_plugin import following, tools
from jobos.server import clock, meetings
from tests import test_fast_records_call as calls
from tests import test_fast_told_beside as beside
from tests.test_fast_told_call import SO_FAR
from tests.test_fast_told_call import at as minute
from tests.test_fast_words_transcript import BEGAN, turn
from tests.test_so_far_agent import DAY, SoFar

P = ring.PERIOD


class InTheAnswers(SoFar):
    """A call from 10:41:33 to 10:43:04 in six recordings that go from 10:30 to 11:00. There were
    words before it."""

    def setUp(self):
        super().setUp()
        self.goes(open=False, periods=6)
        self.heard_up_to(6)
        self.known = self.meeting()["id"]
        self.says(BEGAN + 11 * 60 + 33, BEGAN + 13 * 60 + 4)

    def says(self, since, ended):
        self.store.calls.note(self.client.id, {"since": since, "ended": ended})

    def narrow(self):
        """The records have the meeting around that call alone, from 10:35 to 10:50."""
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET start = ?, \"end\" = ?", (BEGAN + P, BEGAN + 4 * P))

    def test_the_list_has_when_it_was_and_for_how_many_minutes(self):
        self.narrow()
        told = self.listed()
        self.assertEqual([told[key] for key in ("from", "to", "minutes")],
                         [f"{DAY}T10:41:00", f"{DAY}T10:43:00", 2])
        self.assertNotIn("so_far", told)

    def test_a_day_has_the_meetings_that_began_on_it(self):
        """The first recording of this one is of the day before, by the clock of the job. The
        server gives it for both days, because a question by a time can mean either."""
        self.store.job_settings.change("acme", {"zone": "Etc/GMT+12"}, "command")
        midnight = BEGAN + 18 * P
        with self.store.transaction() as db:
            db.execute("DELETE FROM calls")
            db.execute("UPDATE meetings SET start = ?, \"end\" = ?",
                       (midnight - P, midnight + 2 * P))
        self.says(midnight + 93, midnight + 184)
        for day, there in (("2026-03-13", []), (DAY, [f"{DAY}T00:01:00"]), ("2026-03-15", [])):
            told = self.tool("jobos_meetings", day=day)["meetings"]
            self.assertEqual([one["from"] for one in told], there, day)
        self.assertEqual(len(self.tool("jobos_meetings", day=DAY, days=2)["meetings"]), 1)

    def test_the_transcript_has_the_same(self):
        self.narrow()
        answer, told = self.call(), self.listed()
        self.assertEqual([answer[key] for key in ("from", "to")],
                         [told[key] for key in ("from", "to")])

    def test_its_record_has_the_same(self):
        """The identifier looks like a time and is the one of the recordings. An agent that had no
        other told the person that the call began with them."""
        self.narrow()
        self.call()
        written = self.remember()["id"]
        told = self.listed()
        for note in (*self.tool("jobos_recall")["notes"], self.tool("jobos_recall", id=written)):
            self.assertEqual([note[key] for key in ("meeting", "from", "to")],
                             [self.known, told["from"], told["to"]])
            self.assertEqual(note["from"], f"{DAY}T10:41:00")

    def test_so_it_is_while_more_can_come(self):
        """The call was hung up, and the mark stays for some minutes more."""
        self.narrow()
        with self.store.transaction() as db:
            db.execute("UPDATE meetings SET open = 1")
        for told in (self.listed(), self.call()):
            self.assertEqual([told[key] for key in ("from", "to", "so_far")],
                             [f"{DAY}T10:41:00", f"{DAY}T10:43:00", True])
        self.assertEqual(self.listed()["minutes"], 2)

    def test_what_was_read_goes_on_being_all_of_its_recordings(self):
        """A statement of the words before the call rests on this reading too."""
        self.narrow()
        self.call()
        read = tools.was_read(self.settings, "acme", "meeting", self.known)
        self.assertEqual((read.first, read.last), (BEGAN + P, BEGAN + 4 * P))

    def test_an_older_server_says_when_its_recordings_were(self):
        about = tools.Server.about_job

        def older(server, what, *more, **query):
            answer = json.loads(about(server, what, *more, **query))
            told = [*answer.get("meetings", ()), *answer.get("notes", ())]
            for one in (*told, answer.get("meeting", {}), answer.get("note", {})):
                for key in ("began", "ended", "until", "minutes"):
                    one.pop(key, None)
            return json.dumps(answer).encode()

        self.narrow()
        with mock.patch.object(tools.Server, "about_job", older):
            told, answer = self.listed(), self.call()
            self.remember()
            [note] = self.tool("jobos_recall")["notes"]
        self.assertFalse({"from", "to"} & set(note), note)
        self.assertEqual([told[key] for key in ("from", "to", "minutes")],
                         [f"{DAY}T10:35:00", f"{DAY}T10:50:00", 15])
        self.assertEqual([answer[key] for key in ("from", "to")],
                         [f"{DAY}T10:35:00", f"{DAY}T10:50:00"])


class InTheRecord(beside.Beside):
    """The run that writes the record is asked by the time of the meeting, and Hermes puts that
    above what it writes."""

    reports = calls.TheServer.reports

    def setUp(self):
        super().setUp()
        self.goes_on()

    def test_the_run_is_told_the_time_of_the_list(self):
        self.say(0, turn(130, 150, " ".join(["So we begin."] * 10), "me"))
        self.say(5, turn(1, 230, "So we go on."))
        self.reports(call={"since": BEGAN + 4, "ended": BEGAN + 6 * P - 22})
        name = self.told()
        [meeting] = meetings.listed(self.store, "acme", open=True)
        first, last = (minute(meeting[key]) for key in ("began", "until"))
        self.assertEqual((first, last), (minute(BEGAN), minute(BEGAN + 6 * P)))
        self.assertEqual(name.removesuffix(", so far"), f"Meeting of {first} to {last}")
        self.assertIn(f", {first} to {last}, as the skill above says.", self.made()[-1]["prompt"])

    def test_one_that_may_go_on_is_told_up_to_the_last_of_the_words_that_are_there(self):
        """The run writes of no more than these."""
        name = self.told()
        [meeting] = meetings.listed(self.store, "acme", open=True)
        self.assertEqual(name, f"Meeting of {minute(meeting['began'])} to "
                               f"{minute(meetings.nearest(BEGAN + P + 100))}, so far")
        self.assertIn(SO_FAR, self.made()[-1]["prompt"])

    def test_an_older_server_says_when_its_words_were(self):
        """And what is told of these ends with the nearest minute too."""
        answer = {"meeting": {"id": "m", "first": BEGAN + 10, "last": BEGAN + 5 * P + 299,
                              "so_far": False}, "again": BEGAN + 4 * P + 31}
        by = clock.Clock("acme", "UTC", True, lambda moment: 0)
        name, prompt = following.words_for(answer, by)
        self.assertEqual(name, "Meeting of 10:30 to 11:00")
        self.assertIn("An earlier record of it went up to 10:51.", prompt)


if __name__ == "__main__":
    unittest.main()
