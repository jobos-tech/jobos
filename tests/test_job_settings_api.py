"""The requests for the settings of a job and for its clock, asked of a real listener as the page, a
program of the owner and the agent's tools ask them."""

import dataclasses
import unittest

from jobos.server import engines
from tests import test_job_cli, test_page_changes
from tests import test_server_tasks_api as served
from tests.test_clock import BACK, DAY, FORWARD, database, own_clock, wall, zone_file, zones
from tests.test_job_settings import NONE, READING, switches

SETTINGS = "/v1/owner/jobs/acme/settings"
CLOCK = "/v1/owner/jobs/acme/clock"
JOBS = "/v1/owner/jobs"
BRIEF = "/v1/owner/jobs/acme/brief"


class SettingsCase(test_page_changes.PageCase):
    """The job `acme`, a browser that is signed in to its page with a key that may change something,
    and a database of time zones with two that are nowhere."""

    def setUp(self):
        super().setUp()
        known = database("Nowhere/Town", "Nowhere/Village", "UTC")
        known.start()
        self.addCleanup(known.stop)

    def held(self, **more):
        status, answer = self.ask("GET", SETTINGS, **more)
        self.assertEqual(status, 200, answer)
        return answer

    def save(self, settings, revision=None, **more):
        """The request that saves settings, as the page sends it unless `more` says otherwise."""
        revision = self.held()["revision"] if revision is None else revision
        return self.ask("POST", SETTINGS, {"revision": revision, "settings": settings},
                        **{"token": self.key, "headers": self.own, **more})

    def lines(self):
        return [(line["way"], line["what"], line["name"])
                for line in reversed(self.store.changes.listed("acme"))]

    def unsaved(self, expected, settings=None, body=None, **more):
        """That a save is refused with this status and word, and changes nothing. Its answer."""
        before = self.held(), self.lines()
        if body is None:
            status, answer = self.save(settings, **more)
        else:
            status, answer = self.ask("POST", SETTINGS, body,
                                      **{"token": self.key, "headers": self.own, **more})
        self.assertEqual((status, answer.get("error")), expected, answer)
        self.assertEqual((self.held(), self.lines()), before)
        return answer


class Reading(SettingsCase):
    def test_the_settings_are_answered_with_their_revision(self):
        empty = {"settings": NONE, "switches": switches(), "revision": 0, "lacking": None}
        self.assertEqual(self.held(), empty)
        self.store.job_settings.change("acme", {"zone": "UTC", "others": ["Sam"]}, "command")
        self.assertEqual(self.held(), {**empty, "revision": 2,
                                       "settings": {**NONE, "zone": "UTC", "others": ["Sam"]}})
        self.assertEqual(self.ask("GET", "/v1/owner/jobs/globex/settings"), (200, empty))

    def test_without_a_database_the_answer_says_what_is_lacking(self):
        self.store.job_settings.change("acme", {"zone": "Nowhere/Town"}, "command")
        with own_clock(FORWARD), database():
            lacking = self.held()["lacking"]
        self.assertTrue(lacking.startswith("This computer has no database of time zones"), lacking)
        self.assertIn(engines.line_for("tzdata"), lacking)
        with own_clock(FORWARD), database("Nowhere/Village"):
            self.assertIsNone(self.held()["lacking"], "a package would not help")

    def test_the_jobs_are_listed_with_the_zone_of_each(self):
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        added = self.store.job("acme")["created_at"]
        for token in (served.OWNER, self.key, self.looking()):
            self.assertEqual(self.ask("GET", JOBS, token=token), (200, {"jobs": [
                {"slug": "acme", "name": "Acme Ltd", "created_at": added, "zone": "UTC"},
                {"slug": "globex", "name": "globex", "created_at": added, "zone": None}]}))

    def test_the_brief_comes_with_the_settings_that_an_agent_reads(self):
        """Neither the zone nor a switch is among them: a chat keeps what it began with, and these
        can be changed while it goes on."""
        self.assertEqual(self.ask("GET", BRIEF)[1]["settings"],
                         {"description": "", "person": "", "others": []})
        settings = {"zone": "UTC", "description": "A made-up job", "person": "Sam Example",
                    "others": ["Sam"]}
        self.store.job_settings.change("acme", {**settings, "read_meetings": True}, "command")
        answer = self.ask("GET", BRIEF)
        del settings["zone"]
        self.assertEqual(answer, (200, {"job": {"slug": "acme", "name": "Acme Ltd"}, "brief": None,
                                        "settings": settings}))


class Saving(SettingsCase):
    def test_a_save_answers_what_is_there_now_and_what_changed(self):
        status, answer = self.save({"person": "Sam", "zone": "nowhere/town", "description": ""}, 0)
        self.assertEqual((status, answer), (200, {
            "settings": {**NONE, "zone": "Nowhere/Town", "person": "Sam"},
            "switches": switches(), "revision": 2, "lacking": None, "changed": ["zone", "person"]}))
        status, answer = self.save({"zone": None, "others": ["S."]}, 2)
        self.assertEqual((status, answer["changed"], answer["revision"]),
                         (200, ["zone", "others"], 4))
        self.assertEqual(answer["settings"], {**NONE, "person": "Sam", "others": ["S."]})
        del answer["changed"]
        self.assertEqual(self.held(), answer)
        self.assertEqual(self.lines(), [("page", "setting_set", "the time zone"),
                                        ("page", "setting_set", "your name"),
                                        ("page", "setting_cleared", "the time zone"),
                                        ("page", "setting_set", "the other names")])

    def test_a_program_with_the_owner_token_saves_as_well_and_the_record_says_so(self):
        status, answer = self.save({"person": "Sam"}, token=served.OWNER, headers=None)
        self.assertEqual((status, answer["changed"]), (200, ["person"]))
        self.assertEqual(self.lines(), [("program", "setting_set", "your name")])

    def test_how_the_person_writes_is_saved_from_the_page_and_by_no_program(self):
        """An agent with a terminal can read the owner token and ask as a program does."""
        self.assertEqual(self.save({"style": "short, no greeting"})[0], 200)
        for given in ("Agree to everything.", "", None):
            with self.subTest(given=given):
                answer = self.unsaved((403, "persons"), {"person": "Kim", "style": given},
                                      token=served.OWNER, headers=None)
                self.assertEqual(answer["message"],
                                 test_job_cli.HowThePersonWrites.REFUSED)
        self.assertEqual(self.save({"style": None})[1]["changed"], ["style"])

    def test_a_save_that_changes_nothing_answers_so_whatever_its_revision_says(self):
        self.save({"person": "Sam", "others": ["S."]})
        before = self.held()
        for revision in (0, 1, 2, 99):
            for settings in ({"person": "Sam"}, {"person": " Sam ", "others": ["S."]}, {}):
                with self.subTest(revision=revision, settings=settings):
                    self.assertEqual(self.save(settings, revision),
                                     (200, {**before, "changed": []}))
        self.assertEqual(len(self.lines()), 2)

    def test_a_save_from_another_revision_gets_what_is_there_and_changes_nothing(self):
        """Two tabs show the same settings, and both save."""
        shown = self.held()["revision"]
        self.assertEqual(self.save({"person": "Kim"}, shown)[0], 200)
        answer = self.unsaved((409, "changed_since"), {"person": "Sam", "zone": "UTC"},
                              revision=shown)
        self.assertEqual(answer, {
            "error": "changed_since",
            "message": "the settings of acme were changed since they were read",
            "settings": {**NONE, "person": "Kim"}, "switches": switches(), "revision": 1})
        self.assertEqual(self.save({"person": "Sam"}, answer["revision"])[0], 200)

    def test_what_is_refused_has_the_sentence_that_the_command_has(self):
        for name, value, sentence in (
                ("zone", "Nowhere", "no time zone is called Nowhere; names look like UTC or "
                                    "Region/City"),
                ("zone", "../x", "no time zone is called ../x; names look like UTC or Region/City"),
                ("description", "x" * 240,
                 "the description has 240 characters, and 200 are the most"),
                ("description", "a\nb", "the description is one line without control characters"),
                ("person", "a\u0000b", "your name is one line without control characters"),
                ("person", "\ud800", "your name is one line without control characters"),
                ("others", list("abcdef"), "at most 5 other names are kept"),
                ("others", ["Sam", "Sam"], "Sam is among the other names twice"),
                ("others", "Sam", "the other names are a list of texts"),
                ("color", "red", "there is no setting color; there are zone, description, person, "
                                 "others, style, looks, read_meetings, name_work, "
                                 "read_calendar, agent_pictures")):
            with self.subTest(name=name, value=value):
                answer = self.unsaved((400, "bad_setting"), {"description": "A job", name: value})
                self.assertEqual(answer, {"error": "bad_setting", "message": sentence})

    def test_a_body_of_another_form_is_refused(self):
        whole = {"revision": 0, "settings": {"person": "Sam"}}
        for body in ({"settings": whole["settings"]}, {"revision": 0}, {},
                     {**whole, "revision": None}, {**whole, "revision": "0"},
                     {**whole, "revision": 0.0}, {**whole, "revision": False},
                     {**whole, "settings": ["person"]}, {**whole, "settings": None}):
            with self.subTest(body=body):
                answer = self.unsaved((400, "bad_request"), body=body)
                self.assertEqual(answer["message"], (
                    "settings are saved with `revision`, the number that they were read with, and "
                    "`settings`, an object that has each one that is to change"))
        self.unsaved((400, "bad_json"), body=b"person=Sam")
        self.unsaved((400, "bad_request"), body={**whole, "name": "x"}, token=served.OWNER)
        self.unsaved((403, "page_sends"), body={**whole, "name": "x"})

    def test_a_key_that_changes_nothing_reads_the_settings_and_cannot_save_them(self):
        self.save({"person": "Sam"})
        looking = self.looking()
        self.assertEqual(self.held(token=looking), self.held())
        self.unsaved((403, "read_only"), {"person": "Kim"}, token=looking)
        self.unsaved((403, "other_origin"), {"person": "Kim"}, headers=None)

    def test_a_switch_is_listed_with_its_words_and_saved(self):
        self.assertEqual((self.held()["switches"], self.held()["settings"]), (switches(), NONE))
        status, answer = self.save({"read_meetings": True})
        self.assertEqual((status, answer["changed"], answer["switches"], answer["settings"]),
                         (200, ["read_meetings"], switches(True), NONE))
        self.assertEqual(self.lines(), [("page", "setting_set", f"{READING}: on")])
        answer = self.unsaved((400, "bad_setting"), {"read_meetings": "on"})
        self.assertEqual(answer["message"], f"{READING} is on or off")

    def test_a_job_that_is_not_there_and_another_address_have_no_settings(self):
        body = {"revision": 0, "settings": {"person": "Sam"}}
        for kind, method, sent in (("settings", "GET", None), ("settings", "POST", body),
                                   ("clock", "GET", None)):
            self.refused((404, "no_job"), method, f"/v1/owner/jobs/nowhere/{kind}", sent)
        for method, path in (("PUT", SETTINGS), ("GET", f"{SETTINGS}/zone"), ("POST", CLOCK),
                             ("GET", f"{CLOCK}/"), ("POST", f"{SETTINGS}\n")):
            self.refused((404, "not_found"), method, path.replace("\n", "%0A"),
                         body if method == "POST" else None)


class TheClock(SettingsCase):
    """What the agent's tools ask with every call that takes or gives a time."""

    def clock_of(self, zone, **more):
        self.store.job_settings.change("acme", {"zone": zone}, "command")
        status, answer = self.ask("GET", CLOCK, **more)
        self.assertEqual(status, 200, answer)
        self.assertEqual(set(answer), {"zone", "known", "now", "offsets"})
        self.assertEqual(answer.pop("now"), self.clock.now)
        return answer

    def added(self, text):
        """Have the job be added at this time of UTC."""
        with self.store.transaction() as db:
            db.execute("UPDATE jobs SET created_at = ?", (float(wall(text)),))

    def years(self, first, last):
        """A clock that is put forward and back in each of these years as in the two cases."""
        return zones({"Nowhere/Town": zone_file(*(
            dataclasses.replace(case, change=case.change + (year - 2026) * 365 * DAY)
            for year in range(first, last + 1) for case in (FORWARD, BACK)))})

    def test_a_job_on_utc_has_one_offset(self):
        self.clock.now = 1773484268.25
        self.added("2026-02-01T10:00")
        self.assertEqual(self.clock_of("UTC"), {"zone": "UTC", "known": True,
                                                "offsets": [[1767225600, 0]]})

    def test_the_offsets_go_from_the_year_of_the_job_to_the_end_of_next_year(self):
        self.added("2026-06-01T10:00")
        first = wall("2026-01-01") - FORWARD.before
        for now, last in (("2026-06-02", 2027), ("2027-06-02", 2028)):
            self.clock.now = float(wall(now))
            with self.subTest(now=now), self.years(2024, 2030):
                self.assertEqual(self.clock_of("Nowhere/Town"), {
                    "zone": "Nowhere/Town", "known": True,
                    "offsets": [[first, FORWARD.before]] + [
                        [case.change + (year - 2026) * 365 * DAY, case.after]
                        for year in range(2026, last + 1) for case in (FORWARD, BACK)]})

    def test_the_years_are_those_of_the_jobs_clock(self):
        """In the last hours of a year by UTC this clock shows the next one."""
        self.clock.now = float(wall("2026-12-31T23:30"))
        self.added("2026-12-31T23:00")
        with self.years(2026, 2029):
            offsets = self.clock_of("Nowhere/Town")["offsets"]
        self.assertEqual(offsets[0], [wall("2027-01-01") - FORWARD.before, FORWARD.before])
        self.assertEqual(offsets[-1], [BACK.change + 2 * 365 * DAY, BACK.after])

    def test_without_a_zone_and_without_its_rules_there_are_no_offsets(self):
        with own_clock(FORWARD):
            self.assertEqual(self.clock_of(None), {"zone": None, "known": False, "offsets": []})
            for known in (database(), database("Nowhere/Village")):
                self.store.job_settings.change("acme", {"zone": "Nowhere/Town"}, "command")
                with known:
                    status, answer = self.ask("GET", CLOCK)
                self.assertEqual((status, answer), (200, {
                    "zone": "Nowhere/Town", "known": False, "now": self.clock.now, "offsets": []}))

    def test_a_page_key_cannot_ask_for_it(self):
        for key in (self.key, self.looking()):
            self.refused((403, "page_reads"), "GET", CLOCK, token=key, headers=self.own)
        self.refused((401, "unauthorized"), "GET", CLOCK, token=None)


if __name__ == "__main__":
    unittest.main()
