"""A list of deletions that is there and cannot be read. Nobody knows then what must not be
delivered, so nothing of the computer is sent or removed until it can be read, and the person is
told which file it is and what to do."""

import contextlib
import json
import unittest
from unittest import mock

from jobos import files, ring
from jobos.client import deletions
from jobos.client import run as client_run
from tests import care_client_support as support

T0, NOW = support.T0, support.NOW

WITHIN, AFTER = T0 + 300, T0 + 600


class Damaged(support.Computer):
    """A computer that has a recording of a stretch, the list with its deletion, and the recording
    after it. The deletion is an old one, so the loop would go on with it."""

    def setUp(self):
        super().setUp()
        self.gone = self.recording("v", WITHIN)
        self.newest = self.recording("v", AFTER)
        self.path = deletions.deletions_file(self.dirs)
        self.entered = self.deletion(WITHIN, AFTER)
        [self.whole] = json.loads(files.patiently(self.path.read_text, "utf-8"))

    def lists(self):
        """What the file holds in each case, by what is wrong with it."""
        without = {name: value for name, value in self.whole.items() if name != "first"}
        cases = {
            "no JSON": b'[{"id": "' + self.whole["id"].encode(),
            "an empty file": b"",
            "no UTF-8": json.dumps([self.whole]).encode("utf-16"),
            "an object": json.dumps(self.whole),
            "null": "null",
            "a number in the list": [self.whole, 7],
            "an entry without its first moment": [self.whole, without],
            "a first moment that is text": [{**self.whole, "first": str(WITHIN)}],
        }
        return {what: held if isinstance(held, bytes) else
                (held if isinstance(held, str) else json.dumps(held)).encode("utf-8")
                for what, held in cases.items()}

    @contextlib.contextmanager
    def damaged(self, what, held):
        """Put this in the place of the list, and hold that nobody writes over it or removes a
        recording."""
        with self.subTest(what):
            self.path.write_bytes(held)
            yield
            self.assertEqual(self.path.read_bytes(), held, "it is left as it was found")
            self.assertEqual(self.in_the_ring(), [self.gone, self.newest])

    def said(self, why):
        """The sentence of `jobos client status` and `jobos client delete`."""
        return (f"jobos: {self.path} cannot be read: {why}. It is the list of the deletions that "
                "are not finished. Until it can be read, nothing of this computer is sent or "
                "removed. Moving the file away lets recording and delivery go on and forgets "
                "those deletions. So ask for them again before anything is sent: end the recorder "
                "with `jobos client stop`, move the file away, run `jobos client delete` for each "
                "of them, and start the recorder again.\n")

    WHY = "it does not hold a list of deletions"


class TheList(Damaged):
    def test_whoever_reads_or_changes_it_is_told_which_file_it_is(self):
        for case in self.lists().items():
            for asks in (lambda: deletions.entries(self.dirs),
                         lambda: deletions.waiting(self.dirs),
                         lambda: deletions.covered(self.dirs),
                         lambda: deletions.as_they_stand(self.dirs),
                         lambda: deletions.add(self.dirs, T0, T0 + 60, self.known),
                         lambda: deletions.note(self.dirs, self.entered, here=False)):
                with self.damaged(*case):
                    with self.assertRaises(OSError) as caught:
                        asks()
                    self.assertEqual((caught.exception.filename, caught.exception.strerror),
                                     (str(self.path), self.WHY))

    def test_every_field_is_of_its_kind(self):
        """One that is not would have something else removed than what was asked, or nothing."""
        for name, wrong in (
                ("id", (None, 5, "", "x" * 32, "0" * 31, "0" * 33, "A" * 32, "0" * 32 + "\n")),
                ("first", (None, "5", 5.0, True)), ("last", ("5", 5.5, False)),
                ("asked", (None, "5", 5.0, True)), ("closed", ("5", 5.0, True)),
                ("here", (None, 1, "yes")), ("shut", (None, 0, "no")),
                ("request", ("", "waits", 1, True)), ("server", (5, ["x"])),
                ("client", (5, {})), ("job", ("acme", [])), ("answer", ("done", [], 1)),
                ("reason", (5, [])), ("words", (5, {}))):
            for value in wrong:
                with self.subTest(name, value=value):
                    files.write_json(self.path, [{**self.whole, name: value}])
                    with self.assertRaises(deletions.Unreadable):
                        deletions.entries(self.dirs)
        for name, right in (("last", (None, T0)), ("closed", (None, T0)),
                            ("request", (None, "waiting", "done", "closed")),
                            ("server", (None, "x")), ("job", (None, {})), ("answer", (None, {}))):
            for value in right:
                with self.subTest(name, value=value):
                    files.write_json(self.path, [{**self.whole, name: value}])
                    self.assertEqual(getattr(self.entry(), name), value)

    def test_what_an_older_jobos_did_not_write_is_as_it_was_then(self):
        """The four fields that say what was asked for are in every entry."""
        needed = ("id", "first", "last", "asked")
        files.write_json(self.path, [{name: self.whole[name] for name in needed}])
        self.assertEqual(self.entry(), deletions.Deletion(**{
            name: self.whole[name] for name in needed}))
        for name in needed:
            with self.subTest(name), self.assertRaises(deletions.Unreadable):
                files.write_json(self.path, [{other: self.whole[other] for other in needed
                                              if other != name}])
                deletions.entries(self.dirs)

    def test_what_a_newer_jobos_adds_is_passed_over_and_is_not_written_back(self):
        files.write_json(self.path, [{**self.whole, "sooner": True}])
        self.assertEqual(self.entry(), self.entered)
        deletions.note(self.dirs, self.entered, here=False)
        [written] = json.loads(files.patiently(self.path.read_text, "utf-8"))
        self.assertEqual(written, {**self.whole, "here": False})

    def test_no_file_is_an_empty_list(self):
        self.path.unlink()
        self.assertEqual((deletions.entries(self.dirs), deletions.covered(self.dirs)), ([], set()))

    def test_one_that_another_program_writes_for_the_first_time_meanwhile_is_read(self):
        """It is not there at the first look, and there when it is asked whether it is."""
        held = files.patiently(self.path.read_bytes)
        self.path.unlink()
        read, looks = files.read_json, []

        def reads(path, default=None):
            found = read(path, default)
            if path == self.path and not looks:
                self.path.write_bytes(held)
            looks.append(path)
            return found

        with mock.patch.object(files, "read_json", reads):
            self.assertEqual(deletions.entries(self.dirs), [self.entered])


class WhatStops(Damaged):
    def test_no_pass_delivers_anything(self):
        for case in self.lists().items():
            with self.damaged(*case):
                with self.assertRaises(OSError):
                    client_run.deliver_the_rest(self.dirs)
                with self.assertRaises(OSError):
                    client_run.unsent(self.dirs)
                self.assertEqual((self.server.requests, self.server.kept), ([], {}))

    def test_the_loop_removes_nothing_and_asks_the_server_for_nothing(self):
        for case in self.lists().items():
            with self.damaged(*case):
                with self.assertLogs("jobos.client", "WARNING") as said, \
                        self.assertRaises(OSError):
                    self.loop().step()
                self.assertIn(self.WHY, said.output[0])
                self.assertEqual((self.server.requests, self.server.kept), ([], {}))

    def test_the_loop_goes_on_once_the_file_is_as_it_was(self):
        held = files.patiently(self.path.read_bytes)
        self.path.write_bytes(b"[")
        loop = self.loop()
        with self.assertLogs("jobos.client", "WARNING"), self.assertRaises(OSError):
            loop.step()
        self.path.write_bytes(held)
        with self.assertLogs("jobos.client"):
            loop.step()
        self.assertEqual((self.in_the_ring(), list(self.server.kept)), ([self.newest],) * 2)
        self.assertEqual(deletions.entries(self.dirs), [])


class WhatThePersonIsTold(Damaged):
    def test_status_names_the_file_and_what_to_do(self):
        for case in self.lists().items():
            with self.damaged(*case):
                status, out, err = self.command("status")
                self.assertEqual((status, err), (1, self.said(self.WHY)))
                self.assertTrue(out.startswith("Paired with "), "what can be said is said before")

    def test_delete_says_it_before_it_asks_and_writes_nothing_down(self):
        for case in self.lists().items():
            with self.damaged(*case):
                self.assertEqual(self.delete("--last", "10m"), (1, "", self.said(self.WHY)))
                self.assertIsNone(self.question)
                self.assertEqual((self.server.requests, self.flag.exists()), ([], False))

    def test_a_file_that_opens_and_then_fails_is_told_with_the_systems_words(self):
        with self.unreadable():
            for words in (("status",), ("delete", "--last", "10m", "--yes")):
                with self.subTest(words):
                    status, _out, err = self.command(*words)
                    self.assertEqual((status, err), (1, self.said("Input/output error")))

    def test_one_that_is_damaged_while_the_person_reads_the_question(self):
        def types():
            self.path.write_bytes(b"[")
            return "y"

        status, _out, err = self.delete("--last", "10m", types=types)
        self.assertEqual((status, err), (1, self.said(self.WHY)))
        self.assertEqual((self.in_the_ring(), self.path.read_bytes()),
                         ([self.gone, self.newest], b"["))

    def test_every_other_command_that_needs_it_ends_with_its_name(self):
        self.path.write_bytes(b"[")
        said = f"jobos: {self.path} cannot be used: {self.WHY}\n"
        for words in (("upload", "--once"), ("leave",), ("leave", "--delete-recordings")):
            with self.subTest(words):
                self.assertEqual(self.command(*words), (1, "", said))
        self.assertEqual((self.server.requests, self.in_the_ring()),
                         ([], [self.gone, self.newest]))

    def test_what_it_says_to_do_leaves_nothing_of_the_stretch(self):
        """The recorder is stopped, the file moved, the stretch asked for again."""
        self.path.write_bytes(b"[")
        self.path.rename(self.path.with_name("aside.json"))
        with mock.patch("jobos.autostart.runs", return_value=False):
            self.assertEqual(self.delete("--from", str(WITHIN), "--to", str(AFTER))[0], 0)
        with self.assertLogs("jobos.client"):
            self.loop().step()
        self.assertEqual(list(self.server.kept), [ring.segment_name("v", AFTER)])


if __name__ == "__main__":
    unittest.main()
