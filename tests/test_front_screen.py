"""The picture of a moment at which something was left out: the header with which the server says
so, and what `jobos_screen` tells the agent of it. A picture is a text here, as in
`BesideTheServer`."""

import http.client
import json
import unittest
from unittest import mock

from jobos.hermes_plugin import schemas
from jobos.server import timeline
from tests.front_case import MAIL, OUT, SHEET, Log
from tests.test_hermes_plugin import local
from tests.test_hermes_plugin_words import BesideTheServer
from tests.text_search_case import OWNER, P, T0

HEADER = "X-JobOS-Left-Out"


class Case(Log, BesideTheServer):
    began = T0

    def setUp(self):
        super().setUp()
        del self.service.frame      # the listener's own, which has the picture from here
        cut = mock.patch.object(timeline, "cut_frame", return_value=b"a picture")
        cut.start()
        self.addCleanup(cut.stop)
        self.client, self.now = self.studio, T0 + 3600
        self.shown(T0, (0, "one"), ended=T0 + P)

    def picture(self, at, **more) -> dict:
        """The headers of the answer with the picture of a moment, given in seconds after 14:00 as
        an address has it."""
        whole, _, fraction = str(at).partition(".")
        moment = f"{T0 + int(whole)}{'.' + fraction if fraction else ''}"
        query = "".join(f"&{key}={value}" for key, value in more.items())
        connection = http.client.HTTPConnection(*self.address, timeout=60)
        try:
            connection.request("GET", f"/v1/owner/jobs/acme/frame?at={moment}{query}",
                               headers={"Authorization": f"Bearer {OWNER}"})
            response = connection.getresponse()
            self.assertEqual((response.status, response.read()), (200, b"a picture"))
            return dict(response.headers)
        finally:
            connection.close()

    def says_so(self, at, **more) -> bool:
        said = self.picture(at, **more).get(HEADER)
        self.assertIn(said, (None, "1"))
        return said is not None


class TheHeader(Case):
    def test_the_picture_of_a_moment_that_was_left_out_says_so(self):
        """A whole second is asked for with all of it, and an exact moment by itself."""
        self.noted((0, SHEET), (60.4, OUT), (81.2, MAIL), end=P)
        for at, left_out in ((59, False), (60, True), (61, True), (80, True), (81, True),
                             (82, False), ("60.399", False), ("60.400", True), ("81.199", True),
                             ("81.200", False), ("60.000", False)):
            with self.subTest(at=at):
                self.assertIs(self.says_so(at), left_out)

    def test_it_says_so_between_two_files_of_the_log(self):
        self.shown(T0 + P, (0, "one"), ended=T0 + 2 * P)
        self.take(self.log((0, SHEET), (200, OUT), end=299.2), self.log((302.5, OUT), start=302.5,
                                                                       end=400))
        self.assertTrue(self.says_so(301))
        self.assertFalse(self.says_so(400))

    def test_the_log_of_another_computer_says_nothing_of_it(self):
        laptop = self.paired("laptop")
        self.shown(T0, (0, "one"), ended=T0 + P, client=laptop)
        self.noted((0, OUT), end=P, client=laptop)
        self.assertFalse(self.says_so(100, client=self.studio.id))
        self.assertTrue(self.says_so(100, client=laptop.id))

    def test_the_log_of_a_computer_counts_under_each_of_its_pairings(self):
        """A pairing also delivers the recordings that the one before it left on the computer."""
        self.noted((0, OUT), end=2 * P)
        self.store.revoke(self.studio.id)
        again = self.paired("studio")
        self.shown(T0 + P, (0, "one"), ended=T0 + 2 * P, client=again)
        self.assertTrue(self.says_so(P + 100))
        self.assertTrue(self.says_so(P + 100, client=again.id))

    def test_a_picture_is_given_that_was_read_where_no_recording_is_known_to_hold_the_second(self):
        """It was taken after the end that its computer reported."""
        self.shown(T0 + 2 * P, (0, "one"), (3, "two", 3.5), ended=T0 + 2 * P + 2)
        self.assertFalse(self.says_so(f"{2 * P + 3}.500"))
        self.noted((0, OUT), end=3 * P)
        self.assertTrue(self.says_so(f"{2 * P + 3}.500"))

    def test_without_a_log_the_answer_is_the_one_from_before(self):
        self.assertEqual(sorted(self.picture(100)),
                         ["Content-Length", "Content-Type", "Date", "Server"])
        self.noted((0, SHEET), end=P)
        self.assertEqual(sorted(self.picture(100)),
                         ["Content-Length", "Content-Type", "Date", "Server"])

    def test_no_other_answer_has_the_header(self):
        self.noted((0, OUT), end=P)
        for path in (f"/v1/owner/jobs/acme/frame?at={T0 + 2 * P}", "/v1/owner/jobs/acme/segments",
                     f"/v1/owner/jobs/acme/front?start={T0}&end={T0 + P}"):
            self.assertNotIn(HEADER, self.ask(path)[2], path)


class TheTool(Case):
    def screen(self, at: float) -> dict:
        answer = self.tool("jobos_screen", at=local(T0 + at))
        self.assertNotIn("error", answer)
        return answer

    def test_the_answer_says_that_something_was_left_out_and_nothing_more(self):
        before = self.screen(70)
        self.assertNotIn("left_out", before)
        self.noted((0, SHEET), (60, OUT), (81, MAIL), end=P)
        self.assertEqual(self.screen(70), before | {"left_out": True})
        self.assertEqual(self.screen(100), before | {"at": local(T0 + 100), "path": mock.ANY})

    def test_the_model_reads_what_a_gray_picture_is_where_it_takes_instructions(self):
        said = schemas.SCREEN["description"]
        self.assertIn("Where the answer has `left_out` true, the person had something open at that "
                      "moment that JobOS does not record. A plain gray picture shows nothing else: "
                      "do not guess what it was.", said)
        self.noted((0, OUT), end=P)
        self.assertNotIn("guess", json.dumps(self.screen(70)))


if __name__ == "__main__":
    unittest.main()
