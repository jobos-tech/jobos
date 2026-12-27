"""That the server takes no recordings for want of room, as `jobos server clients` and the
server's page say it.

No disk is filled here. Both ask for the free room through `archive.free_room`, and the test
says in its place how many bytes are free.

The page is driven in a headless Chrome as in `tests/test_page2_sight.py`. Where no Chrome is
found, or the one found does not start, those tests are skipped.
"""

import json
import unittest
from unittest import mock

from jobos.client import uploader
from jobos.server import archive, run
from jobos.server.archive import PIECE
from jobos.server.store import Store
from tests import care_records_case, test_server_run as server
from tests.test_page2_sight import RECT, Sized
from tests.test_page_browser import chrome

GB = 1_000_000_000

FREE = 3_140_000_000

NO_ROOM = ("The server takes no recordings now: 3.1 GB are free on its disk, and it keeps 5 GB "
           "free. It goes on by itself when there is more room.")

NOBODY = "No computer is paired. Make a pairing code with: jobos server invite JOB\n"


class Command(server.Case):
    """`jobos server clients`, beside a settings file."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.command("server", "job", "add", "acme")[0], 0)

    def paired(self):
        """Pair a computer. The line of the list that is its own."""
        store = Store(run.store_path(self.dirs))
        try:
            client, _ = store.pair(store.invite("acme"), "laptop", "linux")
        finally:
            store.close()
        return f"{client.id}  {'acme':16} {'linux':8} {'laptop':24} never reported\n"

    def write(self, **settings):
        self.settings.write_text(json.dumps(settings), encoding="utf-8")

    def said(self, free, *words, err=""):
        """What the command prints while `free` bytes are free."""
        with mock.patch.object(archive, "free_room", return_value=free) as self.look:
            self.assertEqual((found := self.command("server", "clients", *words))[::2], (0, err))
        return found[1]

    def test_without_room_it_says_so_after_the_list_with_both_numbers(self):
        listed = self.paired()
        self.assertEqual(self.said(FREE), f"{listed}{NO_ROOM}\n")
        self.write(min_free_gb=20)
        self.assertEqual(self.said(FREE),
                         listed + NO_ROOM.replace("keeps 5 GB", "keeps 20 GB") + "\n")

    def test_it_says_so_where_no_computer_is_paired_as_well(self):
        self.assertEqual(self.said(FREE), f"{NOBODY}{NO_ROOM}\n")

    def test_with_room_it_says_nothing(self):
        listed = self.paired()
        self.assertEqual(self.said(200 * GB), listed)
        self.write(min_free_gb=3)
        self.assertEqual(self.said(FREE), listed)

    def test_with_the_reserve_switched_off_it_says_nothing_and_does_not_look(self):
        listed = self.paired()
        self.write(min_free_gb=0)
        self.assertEqual(self.said(0), listed)
        self.look.assert_not_called()

    def test_the_list_for_a_program_is_as_it_was(self):
        self.paired()
        self.assertEqual(self.said(FREE, "--json"), self.said(200 * GB, "--json"))
        self.assertEqual([one["name"] for one in json.loads(self.said(FREE, "--json"))],
                         ["laptop"])

    def test_beside_a_setting_that_the_server_refuses_it_goes_by_what_holds_without_it(self):
        self.write(min_free_gb=2.5)
        with self.assertRaises(ValueError) as refused:
            run.checked_settings(self.dirs)
        self.assertEqual(self.said(FREE, err=f"jobos: {refused.exception}. This command went "
                                             "on without it.\n"), f"{NOBODY}{NO_ROOM}\n")


class Look(care_records_case.Case):
    """`Archive.no_room`, which both of them ask."""

    def setUp(self):
        super().setUp()
        self.archive.reserve = 5 * GB

    def no_room(self, free):
        with mock.patch.object(archive, "free_room", return_value=free) as self.look:
            return self.archive.no_room()

    def test_a_server_without_room_for_a_piece_of_a_recorder_takes_none(self):
        """A recorder is refused once the next piece of its recording does not fit, and the
        room that is left over the reserve then is less than a piece."""
        self.assertIsNone(self.no_room(5 * GB + PIECE))
        for free in (5 * GB + PIECE - 1, 5 * GB, 0):
            with self.subTest(free=free):
                self.assertEqual(self.no_room(free), {"free": free, "reserve": 5 * GB})

    def test_a_piece_is_as_large_as_the_recorder_sends_it(self):
        self.assertEqual(PIECE, uploader.PIECE)

    def test_the_room_is_asked_where_the_pieces_are_written(self):
        self.no_room(FREE)
        self.look.assert_called_once_with(self.data)
        with mock.patch.object(archive, "free_room", return_value=200 * GB):
            self.deliver(self.paired(), care_records_case.T0)
        self.no_room(FREE)
        self.look.assert_called_once_with(self.data / "incoming")


class Request(care_records_case.Case):
    """`GET /v1/owner/clients`, as the page asks for the computers."""

    def setUp(self):
        super().setUp()
        self.archive.reserve = 5 * GB
        self.paired()
        self.listening()
        self.key = self.service.page.exchange(self.service.page.ticket())

    def no_room(self, free):
        """What the answer says of the room while `free` bytes are free."""
        with mock.patch.object(archive, "free_room", return_value=free):
            status, answer = self.ask("GET", "/v1/owner/clients", self.key)
        self.assertEqual((status, [one["name"] for one in answer["clients"]]), (200, ["laptop"]))
        return answer["no_room"]

    def test_the_answer_has_both_numbers_while_there_is_no_room(self):
        self.assertIsNone(self.no_room(200 * GB))
        self.assertEqual(self.no_room(FREE), {"free": FREE, "reserve": 5 * GB})
        self.assertIsNone(self.no_room(200 * GB), "there is room again")

    def test_the_answer_has_none_where_the_reserve_is_switched_off(self):
        self.archive.reserve = 0
        self.assertIsNone(self.no_room(0))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Page(Sized):
    """The page of a server that has room when it is opened, has none when the person has it
    look again, and has room once more when they do so a second time. A picture stands on it
    meanwhile."""

    WINDOW = (1366, 768)

    STEPS = RECT + """
    function shown() {
      const said = one(".recorded .trouble");
      return Object.assign({ address: "", asked: [] }, sight(),
        { said: said.textContent, role: said.getAttribute("role"), place: lies(said) });
    }
    async function again(what, there) {
      one("#again").click();
      await until(what, function () {
        return Boolean(one(".recorded .trouble").textContent) === there;
      });
      await sleep(100);
      return shown();
    }
    await looked(function () { click(0, "10:00"); });
    seen.before = shown();
    seen.without = await again("the sentence", true);
    seen.after = await again("its end", false);
    """

    @classmethod
    def load(cls):
        """The page asks for the computers twice when it is opened, with the day and with the
        tasks, and once each time it looks again."""
        cls.service.archive.reserve = 5 * GB
        free = iter((200 * GB, 200 * GB, FREE))
        with mock.patch.object(archive, "free_room", lambda directory: next(free, 200 * GB)):
            super().load()

    def test_it_says_so_above_the_computers_and_the_picture_gives_way(self):
        step = self.step("without")
        self.assertEqual((step["said"], step["role"]), (NO_ROOM, "status"))
        self.assertLessEqual(step["place"]["bottom"], step["bars"][0]["top"])
        self.in_sight(step, "place", "picture", "play")
        self.whole(step)

    def test_with_room_it_says_nothing_and_takes_no_place(self):
        for name in ("before", "after"):
            with self.subTest(step=name):
                step = self.step(name)
                self.assertEqual((step["said"], step["place"]["height"]), ("", 0))
                self.in_sight(step, "picture", "play")
        self.assertEqual(self.seen["after"], self.seen["before"])


if __name__ == "__main__":
    unittest.main()
