"""The speech model with which a call is heard: when the server fetches it, what is said meanwhile,
and what comes of a fetch that fails. The package that fetches it is a stand-in here, and nothing
reaches the network."""

import json
import logging
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, words
from jobos.server import engines, live, live_model
from tests.test_live import Child

FETCHES = ("The server fetches the speech model for calls, about 150 MB from Hugging Face. Names "
           "and words come from the moment it is here.")


LATER = FETCHES.replace("Hugging Face.", "Hugging Face, once this call is over.")


def failed(why, again="every 5 minutes"):
    return (f"The speech model for calls could not be fetched: {why} It is tried again {again}. "
            "Names and words come from the moment it is here.")


class Case(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, directory.cleanup)
        self.hub = Path(directory.name, "hub")
        self.enterContext(mock.patch.dict(os.environ, {"HF_HUB_CACHE": str(self.hub)}))
        self.installed = True
        self.enterContext(mock.patch.object(engines, "_importable", lambda _: self.installed))
        logging.disable()
        self.addCleanup(logging.disable, logging.NOTSET)

    def folder(self, name="base"):
        return self.hub / f"models--Systran--faster-whisper-{name}"

    def arrives(self, name="base"):
        """The model is on the disk, whole."""
        whole = self.folder(name) / "snapshots" / "1" / "model.bin"
        whole.parent.mkdir(parents=True, exist_ok=True)
        whole.write_bytes(b"whole")
        return whole

    def half(self, name):
        file = self.folder() / "blobs" / f"{name}.incomplete"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"half")
        return file


class Missing(Case):
    """Which model has to be fetched for the calls."""

    def missing(self, **given):
        return live_model.missing({"transcribe": given})

    def test_it_is_the_one_with_which_a_call_is_heard(self):
        self.assertEqual(live_model.missing({}), "base")
        self.assertEqual(self.missing(model="medium"), "base")
        self.assertEqual(self.missing(model="tiny"), "tiny")
        self.assertEqual(self.missing(live_model="acme/for-calls"), "acme/for-calls")

    def test_one_that_is_here_is_not(self):
        self.arrives("small")
        self.assertEqual(live_model.missing({}), "base", "that one hears the recordings")
        self.half("1")
        self.assertEqual(live_model.missing({}), "base", "it is not whole")
        self.arrives()
        self.assertIsNone(live_model.missing({}))
        self.assertIsNone(self.missing(live_model=str(self.hub)), "a directory of the person's")

    def test_none_is_where_no_call_is_heard_with_it(self):
        self.assertIsNone(self.missing(during_calls=False))
        self.assertIsNone(self.missing(engine="off"))
        self.assertIsNone(self.missing(engine="command", command=["hears"]))
        self.installed = False
        self.assertIsNone(live_model.missing({}))


class Fetching(Case):
    """The model as the server brings it, with a stand-in for the process."""

    def setUp(self):
        super().setUp()
        self.children = []
        self.ticks = 100.0
        self.free = 100_000                     # millions of bytes on the disk
        self.enterContext(mock.patch.object(
            live_model, "time", mock.Mock(monotonic=lambda: self.ticks)))
        self.enterContext(mock.patch.object(live_model.text_pass, "end_child", self.end))
        self.enterContext(mock.patch.object(words, "_free", lambda place: self.free))
        self.model = live_model.Model({}, self.start)

    def start(self, model):
        self.children.append(child := Child(None, model))
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.ends)
        return child

    def end(self, child):
        child.is_ended = True
        child.ends()

    def look(self, wanted=True, seconds=2.0, in_call=False):
        self.ticks += seconds
        self.model.look(wanted, in_call)
        return len(self.children)

    def ends(self, status, **said):
        """The process has ended by itself, and the next look sees it."""
        if said:
            self.children[-1].says(**said)
        self.children[-1].ends(status)
        return self.look()

    def test_it_is_fetched_once_somebody_wants_it_and_never_twice_at_once(self):
        self.assertEqual((self.look(False), self.model.lacks()), (0, ""))
        self.assertEqual(self.look(), 1)
        self.assertEqual(self.children[0].task, "base")
        for _ in range(200):
            self.assertEqual(self.look(), 1)
        self.assertEqual(self.model.lacks(), FETCHES)
        self.arrives()
        self.assertEqual(self.ends(0), 1)
        self.assertEqual(self.model.lacks(), "")
        self.assertTrue(self.children[0].is_ended, "also what it can have left running")
        self.assertEqual(self.look(seconds=3600), 1)

    def test_whoever_has_just_asked_for_names_is_told_before_the_next_look(self):
        self.assertEqual((self.model.told(), self.model.lacks()), (FETCHES, ""))
        self.look()
        self.assertEqual(self.model.told(), FETCHES)
        self.ends(1, error="It could not.")
        self.assertEqual(self.model.told(), failed("It could not."))
        self.arrives()
        self.look(seconds=300)
        self.assertEqual(self.model.told(), "")

    def test_one_that_is_here_is_looked_for_once_a_minute(self):
        whole = self.arrives()
        self.assertEqual(self.look(), 0)
        whole.unlink()
        self.assertEqual(self.look(seconds=59), 0)
        self.assertEqual(self.look(seconds=1), 1, "somebody has removed it")

    def test_a_failure_is_said_and_the_next_try_comes_five_minutes_later(self):
        self.look()
        why = "ConnectionError: the network is unreachable."
        self.assertEqual(self.ends(1, error=why), 1)
        self.assertEqual(self.model.lacks(), failed(why))
        self.assertEqual(self.look(seconds=299), 1)
        self.assertEqual(self.look(seconds=1), 2)
        self.assertEqual(self.model.lacks(), FETCHES)

    def test_a_process_that_ended_without_a_word_is_a_failure_too(self):
        self.look()
        self.ends(-9)
        self.assertEqual(self.model.lacks(),
                         failed("The process that fetches it has ended with status -9."))
        self.look(seconds=300)
        self.assertEqual(self.ends(0), 2, "nor is it tried at once, over and over")
        self.assertEqual(self.model.lacks(), failed("It did not arrive whole."))

    def test_one_that_cannot_be_started_is_as_well(self):
        with mock.patch.object(self.model, "_start", side_effect=OSError(8, "no such program")):
            self.look()
        self.assertEqual(self.model.lacks(), failed("OSError: [Errno 8] no such program."))
        self.assertEqual((self.look(seconds=299), self.look(seconds=1)), (0, 1))

    def test_the_log_has_the_same_reason_once(self):
        logging.disable(logging.NOTSET)
        with self.assertLogs("jobos.server", logging.WARNING) as logged:
            for why in ("No network.", "No network.", "No such model.", "No network."):
                self.look(seconds=300)
                self.ends(1, error=why)
        self.assertEqual([line.rpartition(": ")[2] for line in logged.output],
                         ["No network.", "No such model.", "No network."])

    def test_of_a_fetch_that_failed_nothing_stays_on_the_disk(self):
        """The package begins anew each time, so what is left of each try would fill the disk."""
        others = self.half("of another program")
        self.look()
        own = self.half("1")
        self.ends(1, error="No network.")
        self.assertEqual((own.exists(), others.exists()), (False, True))

    def test_nor_where_windows_holds_the_file_for_a_moment_longer(self):
        """It refuses to remove what a process had open that has just been ended."""
        self.look()
        own, refused = self.half("1"), [PermissionError(13, "it is used by another process")] * 3

        def unlink(path, unlink=os.unlink):
            if refused:
                raise refused.pop()
            unlink(path)

        with mock.patch.object(files, "WINDOWS", True), mock.patch.object(os, "unlink", unlink), \
                mock.patch.object(files.time, "sleep"):
            self.look(False)
        self.assertFalse(own.exists())

    def test_one_that_nobody_wants_any_more_is_ended(self):
        self.look()
        own = self.half("1")
        self.assertEqual(self.look(False), 1)
        self.assertEqual((self.children[0].is_ended, own.exists(), self.model.lacks()),
                         (True, False, ""))
        self.assertEqual(self.look(), 2, "and wanted again it is not waited for")

    def test_it_begins_in_no_call_and_right_after_it(self):
        self.assertEqual(self.model.told(in_call=True), LATER)
        for _ in range(100):
            self.assertEqual(self.look(in_call=True), 0)
        self.assertEqual((self.model.lacks(in_call=True), self.model.told(in_call=True)),
                         (LATER, LATER))
        self.assertEqual(self.look(), 1)

    def test_one_that_has_begun_goes_on_in_a_call(self):
        self.look()
        self.assertEqual(self.look(in_call=True), 1)
        self.assertFalse(self.children[0].is_ended)
        self.assertEqual((self.model.lacks(in_call=True), self.model.told(in_call=True)),
                         (FETCHES, FETCHES))

    def test_one_that_failed_is_tried_again_after_the_call(self):
        self.look()
        self.children[0].says(error="No network.")
        self.children[0].ends(1)
        self.assertEqual((self.look(in_call=True), self.look(in_call=True, seconds=300)), (1, 1))
        self.assertEqual(self.model.lacks(in_call=True),
                         failed("No network.", again="once this call is over"))
        self.assertEqual(self.look(), 2)

    def test_somebody_who_brings_it_in_a_call_is_not_waited_for(self):
        self.look(in_call=True)
        self.arrives()
        self.look(in_call=True)
        self.assertEqual(self.model.lacks(in_call=True), "")

    def test_what_a_call_has_lacked_comes_though_nobody_wants_it_after_that(self):
        """A meeting chat wants it while it is open, and somebody can close that in the call."""
        self.look(in_call=True)
        self.assertEqual((self.look(False), self.look(False)), (1, 1))
        self.assertFalse(self.children[0].is_ended)
        self.children[0].ends(1)
        self.assertEqual((self.look(False), self.look(False, seconds=300)), (1, 2))
        whole = self.arrives()
        self.children[1].ends(0)
        self.look(False)
        whole.unlink()
        self.assertEqual(self.look(False, seconds=3600), 2, "that was for the one call")

    def test_a_bot_that_is_gone_is_owed_nothing(self):
        self.look(in_call=True)
        self.model.end()
        self.assertEqual(self.look(False), 0)
        self.look(in_call=True)
        self.look(False)
        self.model.end()
        self.assertTrue(self.children[0].is_ended)

    def test_the_recordings_keep_their_room_on_the_disk(self):
        self.free = 5_149
        self.assertEqual(self.look(), 0)
        self.assertEqual(self.model.lacks(), failed(
            f"There is too little room for it. 5.1 GB are free on the disk of {self.hub}, and 5.0 "
            "GB are to stay free beside it for the recordings."))
        self.free = 5_150
        self.assertEqual((self.look(seconds=299), self.look(seconds=1)), (0, 1))

    def test_a_system_that_does_not_tell_the_room_is_no_reason(self):
        self.free = None
        self.assertEqual(self.look(), 1)

    def test_a_model_of_the_person_has_no_size_in_the_sentence(self):
        model = live_model.Model({"transcribe": {"live_model": "acme/for-calls"}}, self.start)
        model.look(True)
        self.assertEqual(model.lacks(), FETCHES.replace(", about 150 MB", ""))


PACKAGE = '''"""In the place of `faster-whisper`: it says what it was asked for, and asks nobody."""
import json, os
from pathlib import Path

if os.environ["ORT_DISABLE_TELEMETRY"] != "1":
    raise ImportError("it could report to somebody")
if os.environ.get("STAND_IN") == "broken":
    raise OSError("a library was not found")


def download_model(name, **more):
    folder = Path(os.environ["HF_HUB_CACHE"], "models--Systran--faster-whisper-" + name)
    whole, half = folder / "snapshots" / "1" / "model.bin", folder / "blobs" / "1.incomplete"
    half.parent.mkdir(parents=True)
    half.write_bytes(b"half")
    print("a row of the package", flush=True)
    if os.environ.get("STAND_IN") == "no network":
        raise ConnectionError("the network is unreachable")
    lowest = os.getpriority(os.PRIO_PROCESS, 0) if hasattr(os, "getpriority") else None
    Path(os.environ["HF_HUB_CACHE"], "asked").write_text(json.dumps([name, more, lowest]))
    whole.parent.mkdir(parents=True)
    half.replace(whole)


class WhisperModel:
    def __init__(self, *_, **__):
        raise AssertionError("a model is loaded")
'''


class TheRealProcess(Case):
    """The process as the server starts it, with a stand-in for the package."""

    def setUp(self):
        super().setUp()
        self.hub.mkdir()
        package = self.hub.parent / "beside" / "faster_whisper"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text(PACKAGE, encoding="utf-8")
        self.enterContext(mock.patch.dict(os.environ, {"PYTHONPATH": str(package.parent)}))
        self.enterContext(mock.patch.object(words, "_free", lambda place: None))
        self.model = live_model.Model({}, live.start_fetch)
        self.addCleanup(self.model.look, False)

    def fetched(self, mode=""):
        """What is said once the process is over."""
        with mock.patch.dict(os.environ, {"STAND_IN": mode}):
            self.model.look(True)
        until = time.monotonic() + 60
        while self.model.lacks() == FETCHES and time.monotonic() < until:
            time.sleep(0.02)
            self.model.look(True)
        return self.model.lacks()

    def test_it_fetches_the_model_and_loads_nothing(self):
        self.assertEqual(self.fetched(), "")
        name, more, lowest = json.loads((self.hub / "asked").read_text())
        self.assertEqual((name, more), ("base", {}))
        self.assertIn(lowest, (19, 20, None))
        self.assertIsNone(live_model.missing({}))

    def test_it_says_what_kept_it(self):
        self.assertEqual(self.fetched("no network"),
                         failed("ConnectionError: the network is unreachable."))
        self.assertEqual(list(self.folder().rglob("*.incomplete")), [])

    def test_a_package_that_cannot_be_loaded_is_named(self):
        self.assertIn("The speech recognition is installed and could not be loaded: "
                      "OSError: a library was not found.", self.fetched("broken"))


if __name__ == "__main__":
    unittest.main()
