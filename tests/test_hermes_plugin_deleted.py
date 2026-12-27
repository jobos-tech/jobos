"""The pictures that an agent looked at of a stretch that a person had deleted. The server removes
them where it has the temporary directory of the agent. Hermes gives its tools another one, so the
tools remove them too, before they do their work and by the rule of the server's own removal."""

import json
import os
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from jobos import hermes, ring
from jobos.hermes_plugin import tools
from jobos.server import deletion
from tests import care_records_case
from tests.test_hermes_plugin import EVERY_TOOL, local
from tests.test_hermes_plugin_answers import JOB, STOPPED_SERVER, Beside, refusal
from tests.test_mcp_tools import Served, registered

T0, P = care_records_case.T0, ring.PERIOD
DELETIONS = JOB + "/deletions"

COMPUTERS = {"job": "acme", "computers": []}
"""What `jobos_computers` answers here, whatever becomes of the pictures."""

INSIDE, OUTSIDE = f"screen-{T0 + 100}.jpg", f"screen-{T0 + 5 * P}.jpg"
"""A picture of the stretch that `Looked` has deleted, and one of another time."""


def deleted(first, last, **more):
    """A deletion as the server lists it, which removed what was recorded from `first` to `last`.
    What was asked for lies within that, because whole recordings go."""
    return {"number": 1, "state": "done", "from": first + 10, "to": first + 20, "clients": ["c_1"],
            "keep_notes": False, "day_notes": [], "asked_by": None, "asked_at": T0 + 2 * P,
            "done_at": T0 + 2 * P, "removed": {"from": first, "to": last}, "recordings": 1,
            "bytes": 100, "meetings": 0, "notes": 0, "unfinished": 0, "left": []} | more


class Looked(Beside):
    """The pictures of the job `acme` where its agent looks at them, beside a stand-in for the
    server that lists the deletions which a test gives it."""

    def setUp(self):
        super().setUp()
        self.top = self.where / "jobos-screens"
        self.clock = 0.0        # as on a computer that has just started
        for patch in (mock.patch.object(tempfile, "tempdir", str(self.where)),
                      mock.patch.dict(tools.ASKED, clear=True),
                      mock.patch.object(tools, "time", types.SimpleNamespace(
                          time=time.time, monotonic=lambda: self.clock))):
            patch.start()
            self.addCleanup(patch.stop)
        self.answers["/v1/owner/jobs"] = 200, {"jobs": [{"slug": "acme"}, {"slug": "globex"}]}
        self.listed(deleted(T0, T0 + P - 1))

    def listed(self, *made, job="acme"):
        """Have the server list these deletions of the job."""
        self.answers[f"/v1/owner/jobs/{job}/deletions"] = 200, {"deletions": list(made)}

    def looked(self, *names, job="acme"):
        """Files of these names in the directory for the job's pictures. Their paths."""
        paths = [self.top / job / name for name in names]
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"a picture")
        return paths

    def there(self, job="acme"):
        return sorted(path.name for path in (self.top / job).iterdir())

    def asked(self):
        """How often the server was asked what was deleted of the job `acme`."""
        return [path for _, path, _ in self.listener.asked].count(DELETIONS)

    def ask(self, **change):
        return self.by_the_plugin("jobos_computers", {}, **change)


class WhichOnes(Looked):
    def test_every_tool_has_them_removed_before_it_does_its_work(self):
        # A note that is read by itself is asked for in another place than the list.
        for name, args in (*EVERY_TOOL, ("jobos_recall", {"id": "n"})):
            with self.subTest(tool=name, args=args):
                without = self.by_the_plugin(name, args)
                tools.ASKED.clear()
                self.looked(INSIDE, OUTSIDE)
                del self.listener.asked[:]
                self.assertEqual(self.by_the_plugin(name, args), without)
                self.assertEqual(self.there(), [OUTSIDE])
                asked = [path for _, path, _ in self.listener.asked]
                self.assertEqual(asked[:2], ["/v1/owner/proof", DELETIONS])
                self.assertGreater(len(asked), 2, "the tool did no work of its own")
                (self.top / "acme" / OUTSIDE).unlink()

    def test_they_are_those_that_the_servers_own_removal_takes(self):
        goes = [INSIDE, f"screen-{T0}.jpg", f"c_1-{T0 + P - 1}.jpg",
                f"c_of-another-computer-{T0 + 100}.jpg",
                # The picture of a moment at which nothing was being written is of the recording
                # that began within the next ten seconds.
                f"screen-{T0 - 10}.jpg",
                # What a write that was cut off left. Its moment is not looked at.
                f"screen-{T0 + 40 * P}.123.tmp"]
        stays = [OUTSIDE, f"screen-{T0 - 11}.jpg", f"c_1-{T0 + P}.jpg",
                 # Files that no tool wrote.
                 f"{T0}.jpg", f"screen-{T0}.png", "screen-now.jpg", f"a person's-{T0}.jpg",
                 f"screen-{T0}.jpg.txt"]
        self.looked(*goes, *stays)
        self.looked(INSIDE, job="globex")
        # The server leaves what a tool can still be writing, so it is asked when none can be.
        later = time.time() + deletion.WRITING_SECONDS + 1
        taken, every_one = deletion._looked_at("acme", T0, T0 + P - 1, later)
        self.assertEqual(({path.name for path in taken}, every_one), (set(goes), True))
        self.assertEqual(self.ask(), COMPUTERS)
        self.assertEqual(self.there(), sorted(stays))
        self.assertEqual(self.there("globex"), [INSIDE], "the picture of another job")

    def test_a_recording_whose_end_is_not_known_may_have_gone_on_for_ten_seconds(self):
        """The list has it end with its period and does not say that nobody knows. So what ended
        in the first ten seconds of a period may have gone on to the last of them."""
        for to, last in ((T0 + P - 1, T0 + P - 1), (T0 + P, T0 + P + 10),
                         (T0 + P + 4, T0 + P + 10), (T0 + P + 10, T0 + P + 10),
                         (T0 + P + 11, T0 + P + 11)):
            with self.subTest(seconds=to - T0):
                tools.ASKED.clear()
                self.listed(deleted(T0, to))
                [_, later] = self.looked(f"screen-{last}.jpg", f"screen-{last + 1}.jpg")
                self.ask()
                self.assertEqual(self.there(), [later.name])
                later.unlink()

    def test_every_deletion_counts_from_the_moment_it_was_asked_for(self):
        """One that is not done has its stretch as well: it is to go."""
        self.listed(
            deleted(T0 + 20 * P, T0 + 21 * P - 1, number=3, state="started", done_at=None,
                    unfinished=1, left=[{"kind": "recording", "client": "c_1", "what": "v"}]),
            deleted(T0 + 10 * P, T0 + 11 * P - 1, number=2, removed=None, recordings=0),
            deleted(T0, T0 + P - 1))
        nothing_went = f"screen-{T0 + 10 * P + 15}.jpg"
        self.looked(INSIDE, OUTSIDE, f"screen-{T0 + 20 * P + 200}.jpg", nothing_went)
        self.ask()
        self.assertEqual(self.there(), sorted([OUTSIDE, nothing_went]))

    def test_nothing_goes_where_no_recording_did(self):
        half = f"screen-{T0}.123.tmp"
        for made in ((), (deleted(T0, T0 + P - 1, removed=None, recordings=0),)):
            with self.subTest(made=made):
                tools.ASKED.clear()
                self.listed(*made)
                self.looked(INSIDE, half)
                self.assertEqual(self.ask(), COMPUTERS)
                self.assertEqual((self.there(), self.asked()), (sorted([INSIDE, half]), 1))
                del self.listener.asked[:]

    def test_the_picture_that_a_call_answers_with_is_there(self):
        """Also of a deleted stretch: another computer can have recorded then, and the server
        gives what is left."""
        self.looked(OUTSIDE)
        self.answers[JOB + "/frame"] = 200, b"the other computer's"
        answer = self.by_the_plugin("jobos_screen", {"at": local(T0 + 100)})
        self.assertEqual((self.asked(), Path(answer["path"]).read_bytes()),
                         (1, b"the other computer's"))

    def test_one_that_cannot_be_removed_stays_for_the_next_time(self):
        """Windows removes no file that another program has open."""
        refused, unlink = [], Path.unlink

        def once(path, *args, **kwargs):
            if not refused:
                refused.append(path.name)
                raise PermissionError(13, "The process cannot access the file")
            unlink(path, *args, **kwargs)

        self.looked(INSIDE, f"screen-{T0 + 101}.jpg", f"screen-{T0 + 102}.jpg")
        with mock.patch.object(Path, "unlink", once):
            self.assertEqual(self.ask(), COMPUTERS)
        self.assertEqual((len(refused), self.there()), (1, refused))
        self.clock += tools.ASK_AGAIN_SECONDS
        self.ask()
        self.assertEqual(self.there(), [])


class WhoseDirectory(Looked):
    """Others can write to the temporary directory as well."""

    @unittest.skipUnless(os.name == "posix", "Windows gives each account a directory of its own")
    def test_nothing_goes_from_a_directory_that_is_not_this_accounts(self):
        self.looked(INSIDE)
        with mock.patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(self.ask(), COMPUTERS)
        self.assertEqual((self.there(), self.asked()), ([INSIDE], 0))

    @unittest.skipUnless(os.name == "posix", "a link of this kind needs rights on Windows")
    def test_nothing_goes_through_a_link(self):
        elsewhere = self.tmp / "elsewhere"
        (elsewhere / "acme").mkdir(parents=True)
        victim = elsewhere / "acme" / f"holiday-{T0 + 100}.jpg"
        victim.write_bytes(b"a person's own")
        for link, target in ((self.top, elsewhere), (self.top / "acme", elsewhere / "acme")):
            with self.subTest(link=link.name):
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(target, target_is_directory=True)
                self.assertEqual(self.ask(), COMPUTERS)
                self.assertEqual((victim.exists(), self.asked()), (True, 0))
                link.unlink()

    def test_a_job_that_is_no_short_name_has_no_directory(self):
        """The setting can hold any text, and such a text as part of a path leads to any place."""
        for job, near in (("..", self.where), (str(self.tmp), self.tmp)):
            with self.subTest(job=job):
                self.top.mkdir(exist_ok=True)
                victim = near / "written-by-another-program.tmp"
                victim.write_bytes(b"half a file")
                asked = f"/v1/owner/jobs/{quote(job, safe='')}/deletions"
                self.answers[asked] = 200, {"deletions": [deleted(T0, T0 + P - 1)]}
                self.ask(job=job)
                self.assertTrue(victim.exists())
                self.assertNotIn(asked, [path for _, path, _ in self.listener.asked])


class Asking(Looked):
    def test_where_there_is_no_picture_the_server_is_not_asked(self):
        for what, names, job in (("no directory", (), "acme"), ("an empty one", (), "acme"),
                                 ("the picture of another job", (INSIDE,), "globex"),
                                 ("a file that is no picture", ("notes.txt",), "acme")):
            with self.subTest(what):
                self.looked(*names, job=job)
                self.assertEqual(self.ask(), COMPUTERS)
                self.assertEqual(self.asked(), 0)
                (self.top / "acme").mkdir(parents=True, exist_ok=True)
        # None of these calls counts as one that asked.
        self.looked(INSIDE)
        self.ask()
        self.assertEqual((self.asked(), self.there()), (1, ["notes.txt"]))

    def test_it_is_asked_once_a_minute_at_most(self):
        self.listed()
        self.looked(INSIDE, OUTSIDE)
        for clock, times in ((0, 1), (0.1, 1), (59.9, 1), (60, 2), (119.9, 2), (120, 3)):
            with self.subTest(clock=clock):
                self.clock = clock
                self.assertEqual((self.ask(), self.asked()), (COMPUTERS, times))
            # The deletion comes after the first question and is told by the second.
            self.listed(deleted(T0, T0 + P - 1))
            self.assertEqual(INSIDE in self.there(), times == 1)

    def test_each_job_has_a_minute_of_its_own(self):
        self.listed(deleted(T0, T0 + P - 1), job="globex")
        self.looked(INSIDE)
        self.looked(INSIDE, OUTSIDE, job="globex")
        for job in ("acme", "globex"):
            self.ask(job=job)
        self.assertEqual((self.there(), self.there("globex")), ([], [OUTSIDE]))

    def test_two_calls_at_once_ask_it_once(self):
        """Hermes can run the calls that a model makes together beside each other."""
        self.looked(OUTSIDE)
        both = threading.Barrier(2)

        def monotonic():
            # Both threads meet here, unless the second has to wait for the turn of the first.
            try:
                both.wait(0.5)
            except threading.BrokenBarrierError:
                pass
            return 0.0

        handler = registered(self.settings)["jobos_computers"][2]
        threads = [threading.Thread(target=handler, args=({},)) for _ in range(2)]
        with mock.patch.object(tools.time, "monotonic", monotonic):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(self.asked(), 1)

    def test_where_it_does_not_say_what_was_deleted_nothing_goes_and_the_tool_goes_on(self):
        whole = deleted(T0, T0 + P - 1)
        for what, answer in (
                ("it ends the connection", None),
                ("it fails", refusal(500, "error", "the records cannot be read")),
                ("it is of a JobOS that deletes nothing", refusal(404, "not_found", "nothing")),
                ("what it says is no JSON", (200, b"<html></html>")),
                *(("what it says is something else", (200, said)) for said in (
                    [], {}, {"deletions": None}, {"deletions": [7]}, {"deletions": [{}]},
                    {"deletions": [whole | {"removed": 7}]},
                    {"deletions": [whole, whole | {"removed": {"from": "a", "to": "b"}}]}))):
            with self.subTest(what, answer=answer):
                tools.ASKED.clear()
                del self.listener.asked[:]
                self.answers[DELETIONS] = answer
                self.looked(INSIDE)
                for _ in range(2):      # the second call within the minute does not ask again
                    self.assertEqual(self.ask(), COMPUTERS)
                self.assertEqual((self.there(), self.asked()), ([INSIDE], 1))

    def test_a_server_that_does_not_run_was_not_asked(self):
        """Once it runs, the next call has the pictures removed, also within the minute."""
        self.looked(INSIDE)
        gone = self.names["gone"]
        self.assertEqual(self.ask(state_file=gone), {
            "error": STOPPED_SERVER + f"This is according to {gone}.", "failed": True})
        self.assertEqual(self.there(), [INSIDE])
        self.assertEqual((self.ask(), self.there()), (COMPUTERS, []))


class TheServersList(care_records_case.Case):
    """What the tools take by the list that the server makes of its deletions, beside what the
    server's own removal takes of the same pictures at each of them."""

    def test_no_picture_that_the_server_takes_is_left(self):
        laptop, tower = self.paired("laptop"), self.paired("tower")
        for number, (what, delivered, more) in enumerate((
                ("it was stopped", [(laptop, 0, 120)], 0),
                ("nobody knows its end", [(laptop, 7, None)], 0),
                # The list has the same end for these two, and for the first it is too much.
                ("it went on into the next period", [(laptop, 0, P + 4)], 6),
                ("and nobody knows the end of another", [(laptop, 0, P + 4), (tower, 1, None)], 0),
                ("two ended after each other", [(laptop, 0, 100), (tower, 3, 250)], 0))):
            with self.subTest(what):
                begin = T0 + number * 10 * P
                for client, start, ended in delivered:
                    self.deliver(client, begin + start, None if ended is None else begin + ended)
                where = tools._keep(b"a picture", "acme", begin, None).parent
                for at in (*range(begin - 15, begin + 20), *range(begin + 90, begin + 130),
                           *range(begin + 240, begin + P + 20)):
                    (where / f"screen-{at}.jpg").write_bytes(b"a picture")
                before = {path.name for path in where.iterdir()}
                given, taken = [], deletion._looked_at
                with mock.patch.object(
                        deletion, "_looked_at",
                        side_effect=lambda *reach: given.append(reach) or ([], True)):
                    self.delete(begin + 10, begin + 20)
                [reach] = given
                by_the_server = {path.name for path in taken(*reach)[0]}
                self.assertTrue(by_the_server)
                newest = deletion.listed(self.store, "acme")[0]
                with mock.patch.dict(tools.ASKED, clear=True):
                    tools._drop_deleted(types.SimpleNamespace(
                        job="acme", about_job=lambda what: json.dumps({"deletions": [newest]})))
                gone = before - {path.name for path in where.iterdir()}
                self.assertLessEqual(by_the_server, gone, "a picture was left")
                self.assertEqual(len(gone - by_the_server), more)
                for path in where.iterdir():
                    path.unlink()


class WithTheServer(Served):
    """`jobos mcp` beside the server itself. The program has a temporary directory of its own, as
    the tools of Hermes have."""

    def test_the_picture_of_a_deleted_stretch_goes_at_the_next_use_of_a_tool(self):
        earlier = self.t0 - 2 * P
        for begin in (earlier, self.t0):
            self.index(self.laptop, "v", begin, ended=begin + P - 1)
        program = self.program()
        with mock.patch.object(tempfile, "tempdir", str(program.where)):
            kept, gone = (tools._keep(b"a picture", "acme", begin + 100, None)
                          for begin in (earlier, self.t0))
        owner = tools.Server(hermes.settings(self.dirs, "acme"))
        made = json.loads(owner.to_job("deletions", {
            "from": self.t0 + 10, "to": self.t0 + 20,
            "within": {"from": self.t0, "to": self.t0 + P - 1}}))
        self.assertEqual((made["recordings"], made["unfinished"]), (1, 0))
        self.assertTrue(gone.exists(), "the server has another temporary directory")
        text, failed = self.call(program, "jobos_computers")
        self.assertEqual(([one["name"] for one in json.loads(text)["computers"]], failed),
                         (["laptop"], False))
        self.assertEqual((kept.exists(), gone.exists()), (True, False))


class Numbers(unittest.TestCase):
    def test_those_that_the_plugin_carries_are_the_recorders(self):
        """The plugin's directory is copied into Hermes, and has no `jobos.ring` there."""
        self.assertEqual((tools.PERIOD, tools.LATE_SECONDS), (ring.PERIOD, ring.LATE_SECONDS))


if __name__ == "__main__":
    unittest.main()
