"""Which applications a job's log of the windows has: `GET /v1/owner/jobs/<job>/front` with
`applications=1`, which the page asks for the choice beside its search."""

import unittest
from urllib.parse import urlencode

from jobos.server.text_search import LATEST
from tests import front_case
from tests.care_records_case import T0
from tests.front_case import MAIL, NOTES, OUT, SHEET

OWNER = "the owner's token"
FRONT = "/v1/owner/jobs/acme/front"


class Applications(front_case.Case):
    def setUp(self):
        super().setUp()
        self.studio = self.paired("studio")
        self.listening()

    def names(self, path: str = FRONT, token: str = OWNER, **query) -> list | None:
        status, answer = self.ask(
            "GET", f"{path}?{urlencode({'applications': 1, **query}, doseq=True)}", token)
        self.assertEqual((status, sorted(answer)), (200, ["applications"]), answer)
        return answer["applications"]

    def test_they_are_all_that_were_ever_in_front_each_once_in_the_order_of_their_names(self):
        self.take(self.log((0, SHEET), (20, OUT), (40, MAIL), (60, SHEET)))
        self.take(self.log((0, ("a", "atlas", None)), start=400 * 24 * 3600,
                           end=400 * 24 * 3600 + 300))
        self.assertEqual(self.names(), ["atlas", "LibreOffice Calc", "Mail"])

    def test_one_name_in_two_cases_is_one_application_as_it_is_for_the_search(self):
        self.take(self.log((0, ("a", "firefox", "One")), (20, ("b", "Firefox", "Two")),
                           (40, ("c", "FIREFOX", "Three")), (60, NOTES)))
        self.assertEqual(self.names(), ["FIREFOX", "Text Editor"])

    def test_a_stretch_has_those_that_were_in_front_in_it(self):
        self.take(self.log((0, SHEET), (100, MAIL), (200, NOTES)))
        for start, end, names in ((None, 100, ["LibreOffice Calc"]),
                                  (99, 101, ["LibreOffice Calc", "Mail"]),
                                  (150, 160, ["Mail"]), (200, None, ["Text Editor"]),
                                  (300, 400, []), (-10, 0, [])):
            query = {key: T0 + at for key, at in (("start", start), ("end", end))
                     if at is not None}
            with self.subTest(start=start, end=end):
                self.assertEqual(self.names(**query), names)
        self.assertEqual(len(self.names(start=0, end=LATEST)), 3, "of any length")

    def test_client_names_the_pairings(self):
        self.take(self.log((0, SHEET)))
        self.take(self.log((0, MAIL)), client=self.studio)
        self.assertEqual(self.names(client=self.client.id), ["LibreOffice Calc"])
        self.assertEqual(self.names(client=[self.client.id, self.studio.id]),
                         ["LibreOffice Calc", "Mail"])

    def test_where_no_computer_of_the_job_has_a_log_there_is_no_list(self):
        """And where one has a log, the list of another computer, of another time or of what was
        left out is empty."""
        self.assertIsNone(self.names())
        self.take(self.log((0, OUT)))
        self.assertEqual(self.names(), [])
        self.assertEqual(self.names(client=self.studio.id), [])
        self.assertEqual(self.names(start=T0 + 5000, end=T0 + 6000), [])
        self.store.add_job("globex", "Globex")
        self.assertIsNone(self.names("/v1/owner/jobs/globex/front"))

    def test_a_page_key_that_only_reads_has_them(self):
        self.take(self.log((0, SHEET)))
        key = self.service.page.exchange(self.service.page.ticket(True))
        self.assertEqual(self.names(token=key), ["LibreOffice Calc"])

    def test_a_stretch_that_ends_before_it_begins_is_refused(self):
        status, answer = self.ask("GET", f"{FRONT}?applications=1&start={T0}&end={T0 - 1}", OWNER)
        self.assertEqual((status, answer["error"]), (400, "bad_query"))


if __name__ == "__main__":
    unittest.main()
