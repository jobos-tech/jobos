"""A person lets the agents of a job have the words on its screens and not the pictures: the switch
`agent_pictures`, at the listener and in the tool that hands out a picture."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import cli, hermes
from jobos.hermes_plugin import tools
from jobos.server import page, timeline
from tests.test_job_cli import CommandCase
from tests.test_mcp_tools import Served, registered
from tests.test_reads_requests import Case
from tests.text_search_case import T0, P


class AtTheListener(Case):
    """A picture is a text here, as `Case` has it."""

    def setUp(self):
        super().setUp()
        self.recorded(T0, T0 + P)

    def asked(self, status, **more):
        """What a request for a picture is answered: the picture, or the word and the sentence."""
        answer = self.agent(f"frame?at={T0}", status=status, **more)
        return answer if status == 200 else json.loads(answer)

    def pictures(self, on, job="acme"):
        self.store.job_settings.change(job, {"agent_pictures": on}, "command")

    def test_an_agent_gets_pictures_unless_the_person_says_no(self):
        self.assertEqual(self.asked(200), b"a picture")
        self.pictures(False)
        self.assertEqual(self.asked(409), {"error": "pictures_off", "message": (
            "the person gives no picture of the screens of this job to agents and other programs; "
            "the words that stood on the screens are to be had as before")})
        self.pictures(None)
        self.assertEqual(self.asked(200), b"a picture")

    def test_a_program_that_names_no_agent_is_refused_as_well(self):
        """An older copy of the plugin does not say who asks."""
        self.pictures(False)
        self.assertEqual(self.asked(409, name=None)["error"], "pictures_off")

    def test_the_page_shows_the_picture_all_the_same(self):
        self.pictures(False)
        key = self.service.page.exchange(self.service.page.ticket())
        self.assertEqual(self.asked(200, token=key, Host=f"127.0.0.1:{self.address[1]}"),
                         b"a picture")

    def test_a_recording_with_the_picture_is_refused_as_the_picture_is(self):
        """No tool asks for one, and a program that knows the address could."""
        key = self.service.page.exchange(self.service.page.ticket())
        by_page = {"token": key, "Host": f"127.0.0.1:{self.address[1]}"}
        with mock.patch.object(page, "played", return_value={"a": "recording"}):
            for on, status in ((True, 200), (False, 409)):
                self.pictures(on)
                answer = json.loads(self.agent(f"play?at={T0}", status=status))
                self.assertEqual(answer.get("error"), None if on else "pictures_off")
                self.agent(f"play?at={T0}", **by_page)

    def test_the_switch_is_that_of_the_job_and_stops_nothing_but_pictures(self):
        self.store.add_job("globex")
        self.pictures(False, "globex")
        self.assertEqual(self.asked(200), b"a picture")
        self.pictures(False)
        for what in (f"activity?start={T0}&end={T0 + 60}", "search?words=yard", "segments"):
            self.agent(what)

    def test_a_job_that_is_not_there_is_refused_as_before(self):
        del self.service.frame          # the one that looks into the archive
        self.assertEqual(self.asked(404, job="/v1/owner/jobs/globex")["error"], "no_job")

    def test_a_picture_that_was_refused_leaves_no_line(self):
        self.pictures(False)
        self.asked(409)
        self.assertEqual(self.rows(), [])


class ByTheTool(Served):
    def test_the_tool_says_why_there_is_none_and_that_the_words_are_to_be_had(self):
        self.index(self.laptop, "v", self.t0)
        self.store.job_settings.change("acme", {"agent_pictures": False}, "page")
        with mock.patch.object(tempfile, "tempdir", str(self.tmp)):
            by_hermes = json.loads(registered(hermes.settings(self.dirs, "acme"))[
                "jobos_screen"][2]({}))
        by_mcp, failed = self.call(self.program(), "jobos_screen")
        self.assertEqual((json.loads(by_mcp), failed), (by_hermes, False))
        self.assertEqual(by_hermes, {"error": tools.NO_PICTURES, "code": "pictures_off"})
        for part in ("The person gives agents no pictures", "jobos_activity", "jobos_search"):
            self.assertIn(part, tools.NO_PICTURES)
        self.assertNotIn("agent-pictures", tools.NO_PICTURES, "an agent could run the command")


class ByTheCommand(CommandCase):
    def test_the_person_saves_a_picture_all_the_same(self):
        self.set("--agent-pictures", "off")
        target = Path(os.environ["JOBOS_HOME"]) / "picture.jpg"
        with mock.patch.object(timeline, "frame", return_value=b"a picture"), \
                contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["server", "frame", "acme", "--at", "1773483600", "-o", str(target)])
        self.assertEqual((code, target.read_bytes()), (0, b"a picture"))


if __name__ == "__main__":
    unittest.main()
