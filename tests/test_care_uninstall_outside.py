"""`jobos uninstall`: what lies outside JobOS's three directories and is shared by every JobOS of
the account: the reader's side in Chrome, a Mac's application, and beside them the agents."""

import contextlib
import errno
import io
import itertools
import json
import os
import plistlib
import shutil
import socket
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import cli, files, hermes, own_files, paths, uninstall
from jobos.client import api, leaving, pairing
from jobos.client.reader import browser
from jobos.client.reader import run as reader_run
from jobos.client.recorder import macos, macos_build
from tests.care_uninstall_support import T0, Computer, listing
from tests.test_care_agents_remove import STOCK

CHROME = browser.ChromeUse
CHROME_USE = f'''#!{sys.executable} -S
import json, os, sys
if sys.argv[1:] == ["--version"]:
    print("chrome-use 1.7.4")
    sys.exit()
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "asked.jsonl"), "a") as log:
    log.write(json.dumps([sys.argv[1:], os.environ.get("AGENT_BROWSER_SESSION")]) + "\\n")
print(json.dumps({{"success": True, "data": {{}}}}))
'''


class Shared(Computer):
    """One home, beside which another one can appear."""

    def another_home(self):
        """A JobOS in another directory, of which the server runs."""
        elsewhere = paths.dirs({"JOBOS_HOME": str(self.tmp / "another")})
        return [uninstall.Process(11, 1, "server", elsewhere)]

    FOR_IT = "the JobOS in {} (its server runs)"

    def for_it(self):
        return self.FOR_IT.format(self.tmp / "another")

    def removal(self, step, *more, appears=False):
        """What one step notes. With `appears` the other home is there once the look is over."""
        plan, report = uninstall.look(self.dirs), uninstall.Report()
        if appears:
            self.assertEqual(plan.sharing, "")
            self.listed = self.another_home()
        step(plan, report, *more)
        return report


class Reader(Shared):
    def setUp(self):
        super().setUp()
        self.programs.add("chrome-use")
        self.ended_ones = []
        self.fails = None
        test = self

        class Chrome:
            def __init__(self, job, program, dirs):
                self.job, self.program = job, program
                self.session = f"jobos-{job}"
                self.directory = dirs.state / "reader" / self.session

            def end(self):
                test.ended_ones.append((self.job, self.program))
                if test.fails:
                    raise test.fails

        self.enterContext(mock.patch.object(browser, "ChromeUse", Chrome))
        self.paired()

    def reads(self):
        reader_run.switch_on(self.dirs, ["You"])

    def step(self, **more):
        return self.removal(uninstall._end_reader, **more)

    @staticmethod
    def step_of(plan):
        report = uninstall.Report()
        uninstall._end_reader(plan, report)
        return report

    def test_the_session_of_the_job_is_ended(self):
        self.reads()
        report = self.step()
        self.assertEqual(self.ended_ones, [("acme", sys.executable)])
        self.assertEqual(report, uninstall.Report(removed=[
            "The reader's tab in Chrome is closed, and what `chrome-use` ran for it has ended."]))

    def test_a_session_of_a_reader_that_is_off_is_ended_without_a_word(self):
        """It had ended when the reader was switched off, unless the recorder was gone then."""
        self.put(self.dirs.state / "reader" / "jobos-globex" / "recorder.lock")
        self.assertEqual(self.step(), uninstall.Report())
        self.fails = browser.BrowserError("not_connected", browser.CLOSED)
        self.assertEqual(self.step(), uninstall.Report())
        self.assertEqual([job for job, _ in self.ended_ones], ["globex", "globex"])

    SAID = ("No space left on device", "It is full.", "Is it full?")

    def test_what_others_say_ends_with_one_full_stop_where_a_sentence_follows(self):
        """The system's words have none at their end, and those of a program can have one. The words
        of Chrome, of Hermes, of uv, of SQLite and of what ends a role stand in front of a sentence
        of the command."""
        self.reads()
        self.agent()
        self.put(self.dirs.data / "server.db", 4000)
        plan, tool = uninstall.look(self.dirs), uninstall.Tool(
            Path(self.tmp / "tools" / "jobos"), (sys.executable, "uv"))
        for said in self.SAID:
            ends = said if said.endswith("?") else said.rstrip(".") + "."
            self.fails = browser.BrowserError("failed", said)
            stands = {
                f"runs for it: {ends} With Chrome open, ": self.step_of(plan).left,
                f"The reason: {ends} Until then ": self.of_a_role(said, True),
                f"something may be left: {ends}\n": self.of_a_role(said, False),
                f"because it cannot be read: {ends} It is left.": uninstall._unread(
                    [SimpleNamespace(path="/x", error=said)])}
            with mock.patch.object(hermes, "remove", return_value=(
                    [], [f"One file: {said}", f"Another: {said}"])):
                stands[f"One file: {ends} Another: {ends} Once that is put right, "] = (
                    self.removal(uninstall._leave_agents, mock.Mock()).left)
            with mock.patch.object(uninstall.sqlite3, "connect",
                                   side_effect=uninstall.sqlite3.OperationalError(said)):
                stands[f"could not be read: {ends}\n"] = uninstall.look(self.dirs).notes
            with mock.patch.object(hermes.Hermes, "home",
                                   side_effect=hermes.HermesFailed(("config", "path"), said)):
                stands[f"plugin cannot be told: `hermes config path` failed: {ends}\n"] = (
                    uninstall.look(self.dirs).notes)
            with mock.patch.object(uninstall, "_do", side_effect=uninstall.Refused(said)):
                stands[f"uv keeps JobOS as a tool, and {ends}\n"] = [
                    uninstall._as_uv_says(tool).stays]
            with mock.patch.object(os, "rmdir", side_effect=OSError(errno.EIO, said)):
                (self.tmp / "empty").mkdir(exist_ok=True)
                stands[f"with nothing in it: {ends}\n"] = uninstall._drop_directories(self.dirs, [
                    SimpleNamespace(path=str(self.tmp / "empty"), top=str(self.tmp), leads_to="",
                                    kind=own_files.Kind.DIRECTORY, own=True)])
            for sentence, lines in stands.items():
                with self.subTest(sentence):
                    self.assertIn(sentence, "\n".join((*lines, "")))

    def of_a_role(self, said, runs):
        """What is said of the server, which something keeps from ending, as it does `said`."""
        plan, report, there = uninstall.look(self.dirs), uninstall.Report(), [True]

        def stop(*_):
            there[0] = runs
            return [said]

        with mock.patch.multiple(
                uninstall, _stop=stop, GONE_SECONDS=0, _runs=lambda *_: there[0],
                _at_login=lambda *_: ("", ())):
            uninstall._end("server", plan, report, mock.Mock())
        return report.left

    def test_a_session_that_cannot_be_ended_is_named_with_the_line_that_ends_it(self):
        self.reads()
        self.fails = browser.BrowserError("not_connected", browser.CLOSED)
        line = uninstall._end_by_hand(sys.executable, "jobos-acme")
        there, switch = self.dirs.state / "reader" / "jobos-acme", reader_run.switch_file(self.dirs)
        self.assertEqual(self.step(), uninstall.Report(needed=[there, switch], left=[
            "The reader's tab in Chrome, and what `chrome-use` runs for it: Chrome is closed, or "
            f"the chrome-use extension in it is not connected. With Chrome open, `{line}` ends "
            f"both, and so does `jobos uninstall`, for which {there} and {switch} stay."]))
        self.assertTrue(line.startswith("AGENT_BROWSER_SESSION=jobos-acme "))
        with mock.patch.object(uninstall.autostart, "_system", lambda: "win32"):
            self.assertEqual(uninstall._end_by_hand(r"C:\it's\chrome-use.exe", "jobos-acme"),
                             "$env:AGENT_BROWSER_SESSION = 'jobos-acme'; & "
                             r"'C:\it''s\chrome-use.exe' close")

    def test_a_session_that_was_left_open_is_found_again_and_switches_no_reader_on(self):
        """The next run has no pairing any more that names the job. And whoever pairs the computer
        anew has switched no reader on."""
        self.reads()
        self.fails = browser.BrowserError("not_connected", browser.CLOSED)
        for number in range(2):
            with self.subTest(number=number):
                plan = uninstall.look(self.dirs)
                self.assertEqual((plan.reads, plan.sessions), (True, ("jobos-acme",)))
                self.assertIn("the tab of the reader of chats in Chrome", str(plan.removed))
                pairing.clear(self.dirs)
                reader_run.forget(self.dirs)
                self.assertEqual(len(self.step_of(plan).left), 1)
                self.assertEqual(reader_run.switch(self.dirs), reader_run.Switch())
                self.assertEqual(files.read_json(reader_run.switch_file(self.dirs)),
                                 {"on": False, "left_open": True})
                there = self.dirs.state / "reader" / "jobos-acme"
                self.assertTrue(there.is_dir())
        self.fails = None
        plan, switch = uninstall.look(self.dirs), reader_run.switch_file(self.dirs)
        self.assertIn("the tab of the reader of chats in Chrome, which an earlier `jobos "
                      f"uninstall` could not close and for which {there} and {switch} stayed",
                      map(str, plan.removed))
        self.assertTrue(switch.exists())
        self.assertEqual(self.step_of(plan).left, [])
        self.assertFalse(switch.exists(), "it has said what it was there to say")
        self.assertEqual([job for job, _ in self.ended_ones], ["acme"] * 3)

    def is_left_open(self):
        """An earlier run has ended the pairing and could not end the session."""
        self.paired()
        self.reads()
        plan = uninstall.look(self.dirs)
        pairing.clear(self.dirs)
        reader_run.forget(self.dirs)
        self.fails = browser.BrowserError("not_connected", browser.CLOSED)
        self.assertEqual(len(self.step_of(plan).left), 1)
        self.fails = None

    def asked(self, *words):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = cli.main(["client", *words])
        return status, out.getvalue()

    def test_a_computer_that_is_paired_anew_after_that_is_as_one_that_never_had_a_reader(self):
        """For whoever reads the switch, and for whoever switches the reader on."""
        self.enterContext(mock.patch("time.time", return_value=float(T0)))   # which both print
        told = []
        for left_open in (False, True):
            if left_open:
                self.is_left_open()
            self.paired(client="c_00000000beef")
            self.assertEqual(reader_run.switch(self.dirs), reader_run.Switch())
            before = self.asked("reader", "status")
            on = self.asked("reader", "on", "--name", "You")
            held = files.read_json(reader_run.switch_file(self.dirs))
            self.assertGreater(held.pop("since"), 0)
            told.append((before, on, held, self.asked("reader", "status")))
            self.assertFalse(uninstall._left_open(self.dirs))
            reader_run.forget(self.dirs)
        self.assertEqual(*told)
        self.assertIn("The reader is on: ", told[0][1][1])

    def test_leaving_without_a_removal_takes_the_switch_away_as_ever(self):
        for left_open in (False, True):
            with self.subTest(left_open=left_open), \
                    mock.patch.object(api.Api, "leave", return_value=api.TOLD):
                self.is_left_open() if left_open else self.reads()
                self.paired()
                status, said = self.asked("leave")
                self.assertEqual(status, 0, said)
                self.assertFalse(reader_run.switch_file(self.dirs).exists())

    def test_a_reader_of_a_new_pairing_is_not_ended_for_what_was_left_open(self):
        self.is_left_open()
        self.paired()
        pairing.save(self.dirs, replace(pairing.load(self.dirs),
                                        job={"slug": "globex", "name": "Globex"}))
        self.assertEqual(uninstall.look(self.dirs).sessions, ("jobos-acme",))

    def test_the_switch_stays_as_it_is_where_the_pairing_does(self):
        self.reads()
        self.fails = browser.BrowserError("not_connected", browser.CLOSED)
        plan = replace(uninstall.look(self.dirs), stuck="a link is in the way")
        self.assertEqual(len(self.step_of(plan).left), 1)
        self.assertTrue(reader_run.switch(self.dirs).on)

    def test_a_switch_that_cannot_be_read_is_none_that_was_left_open(self):
        for held in ("[]", "{", '{"left_open": "yes"}', '{"left_open": 1}'):
            with self.subTest(held):
                self.dirs.config.joinpath("reader.json").write_text(held, encoding="utf-8")
                self.assertFalse(uninstall.look(self.dirs).reads)
        with mock.patch.object(files, "read_json", side_effect=PermissionError(13, "x")):
            self.assertFalse(uninstall._left_open(self.dirs))

    def test_another_home_keeps_the_session_and_is_looked_for_at_this_moment(self):
        self.reads()
        self.assertEqual(self.step(appears=True), uninstall.Report(kept=[
            f"The reader's tab in Chrome stays for {self.for_it()}."]))
        self.assertEqual(self.ended_ones, [])

    def test_while_the_recorder_runs_the_session_is_its_own(self):
        self.reads()
        for runs, ended in ((True, 0), (None, 0), (False, 1)):
            with self.subTest(runs), mock.patch.object(
                    uninstall, "_runs", lambda role, *_: runs if role == "client" else True):
                self.assertEqual(self.step().removed != [], runs is False)
                self.assertEqual(len(self.ended_ones), ended)

    def test_without_the_program_there_is_nobody_to_ask(self):
        self.reads()
        self.programs.discard("chrome-use")
        self.assertEqual(self.step(), uninstall.Report())

    def test_the_line_that_ends_a_session_names_it_as_the_browsers_module_does(self):
        """The name of a directory can be anything, and would be read by the shell."""
        self.reads()
        self.put(self.dirs.state / "reader" / "jobos-a; b" / "x")
        session = CHROME("a; b", "chrome-use", dirs=self.dirs).session
        self.assertNotEqual(session, "jobos-a; b")
        away = browser.BrowserError("no", "It is away.")
        with mock.patch.object(browser, "ChromeUse", CHROME), \
                mock.patch.object(CHROME, "end", side_effect=away):
            left = self.step().left
        named = f"AGENT_BROWSER_SESSION={session} "
        self.assertEqual(len([one for one in left if named in one]), 1)
        self.assertNotIn("a; b ", str(left).replace(str(self.dirs.state), ""))

    def test_a_session_that_another_program_of_jobos_has_now_is_left(self):
        self.reads()
        with reader_run.lease(self.dirs.state / "reader" / "jobos-acme"):
            report = self.step()
        self.assertEqual((len(report.left), self.ended_ones), (1, []))


class ChromeUse(Shared):
    @unittest.skipUnless(os.name == "posix", "starts a script by its first line")
    def test_the_program_is_asked_to_close_the_session_and_nothing_else(self):
        own = self.home / ".local" / "bin" / "chrome-use"
        self.put(own).write_text(CHROME_USE, encoding="utf-8")
        own.chmod(0o755)
        listening = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listening.close)
        address = self.put(self.home / ".chrome-use" / "default-cdp-url")
        address.write_text(f"ws://127.0.0.1:{listening.getsockname()[1]}/x", encoding="utf-8")
        self.paired()
        reader_run.switch_on(self.dirs, ["You"])
        with mock.patch.object(uninstall, "program", lambda name: (
                [str(own)] if name == "chrome-use" else self.a_program(name))):
            report = self.removal(uninstall._end_reader)
        self.assertEqual((len(report.removed), report.left), (1, []))
        asked = (own.parent / "asked.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line) for line in asked], [[["--json", "close"],
                                                                 "jobos-acme"]])


class Application(Shared):
    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    RESETS = [["tccutil", "reset", "ScreenCapture", "tech.jobos.recorder"],
              ["tccutil", "reset", "Microphone", "tech.jobos.recorder"],
              ["tccutil", "reset", "AppleEvents", "tech.jobos.recorder"],
              ["tccutil", "reset", "Accessibility", "tech.jobos.recorder"]]
    NOTES = ["defaults", "delete", "tech.jobos.recorder"]

    def setUp(self):
        super().setUp()
        self.programs |= {"tccutil", "defaults"}
        self.macs = self.tmp / "Applications of the Mac"
        self.macs.mkdir()
        self.place = self.home / "Applications" / "JobOS.app"
        self.opened = []
        for change in (
                mock.patch.object(macos, "app_dirs",
                                  lambda: (self.home / "Applications", self.macs)),
                mock.patch.object(macos, "allowed", self.opened.append)):
            self.enterContext(change)
        self.runs_macos("27.2")

    def runs_macos(self, release):
        self.enterContext(mock.patch.object(uninstall.private_mac.platform, "mac_ver",
                                            lambda: (release, ("", "", ""), "arm64")))

    def app(self, place=None, **more):
        return super().app(place or self.place, **more)

    def step(self, still=(), **more):
        return self.removal(uninstall._remove_application, set(still), **more)

    def made(self):
        return self.calls("tccutil", "defaults", app=True)

    def test_macos_forgets_the_application_while_it_is_there_and_then_it_goes(self):
        self.app()
        build = self.put(self.place.parent / ".jobos-build-ab_9xy01" / "JobOS.swift").parent
        beside = [self.neighbor(self.place), self.neighbor(self.place, "Another.app/Contents/x"),
                  self.neighbor(self.place, ".jobos-build-mine/x"),
                  self.neighbor(self.place, "JobOS.app.txt")]
        report = self.step()
        self.assertEqual(self.made(), [[*words, True] for words in (*self.RESETS, self.NOTES)])
        self.assertEqual(self.opened, [str(self.place / "Contents" / "MacOS" / "JobOS")])
        self.assertFalse(self.place.exists() or build.exists())
        self.whole(*beside)
        self.assertEqual(report, uninstall.Report(removed=[
            f"{self.place} is removed, and macOS was told to forget what it allowed it.",
            f"What was left of a build of the application is removed from {self.place.parent}."]))

    def test_macos_27_3_forgets_the_permission_for_single_applications_too(self):
        """`Accessibility` leaves that one in force there, and an older `tccutil` ends with an error
        where it does not know the word."""
        self.runs_macos("27.3.1")
        self.app()
        self.step()
        one = ["tccutil", "reset", "AccessibilityPerTarget", "tech.jobos.recorder"]
        self.assertEqual(self.made(), [[*words, True] for words in (*self.RESETS, one, self.NOTES)])

    def test_where_macos_does_not_forget_the_application_stays(self):
        for refused in ("tccutil reset ScreenCapture", "tccutil reset Microphone",
                        "tccutil reset Accessibility", "tccutil reset AppleEvents"):
            with self.subTest(refused=refused), mock.patch.dict(os.environ, {
                    "FAKE_REFUSES": refused, "FAKE_REFUSAL": "tccutil: Failed to reset."}):
                self.app()
                report = self.step()
                self.assertTrue((self.place / "Contents" / "Info.plist").is_file())
                self.assertEqual(report.removed, [])
                self.assertEqual(report.left, [
                    f"{self.place} stays, because macOS did not forget what it allowed it: "
                    f"`{refused} tech.jobos.recorder` failed: tccutil: Failed to reset. In System "
                    "Settings, under Privacy & Security, select JobOS in the lists of Screen & "
                    "System Audio Recording, of Microphone and of Device Control and Data Access "
                    "and press the minus sign, and turn its switches under Automation off. Then "
                    f"`{uninstall._by_hand(self.place, whole=True)}` removes it."])
        self.assertEqual(self.calls("defaults"), [])
        self.programs -= {"tccutil"}
        self.assertIn("the program `tccutil` was not found", self.step().left[0])
        self.assertTrue(self.place.exists())

    def test_preferences_that_were_never_written_are_no_failure(self):
        for never in ("Domain (tech.jobos.recorder) not found.\nDefaults have not been changed.",
                      "Error: Domain 'tech.jobos.recorder' not found.\n"      # of macOS 27.2
                      "Defaults have not been changed."):
            with self.subTest(never), mock.patch.dict(os.environ, {
                    "FAKE_REFUSES": "defaults", "FAKE_REFUSAL": never}):
                self.app()
                self.assertEqual(self.step().left, [])
        self.app()
        self.put(self.home / "Library" / "Preferences" / "tech.jobos.recorder.plist")
        with mock.patch.dict(os.environ, {"FAKE_REFUSES": "defaults", "FAKE_REFUSAL": "no."}):
            report = self.step()
        self.assertEqual((report.left, report.kept), ([
            "The application's preferences: `defaults delete tech.jobos.recorder` failed: no. "
            "`defaults delete tech.jobos.recorder` removes them."], []), "it is said once")
        self.assertFalse(self.place.exists())

    def test_the_file_of_its_preferences_goes_once_nothing_is_in_it(self):
        """macOS empties it and leaves it, and can write that a moment after `defaults` has ended.
        What is in it was the application's, unless macOS has deleted nothing."""
        held = self.home / "Library" / "Preferences" / "tech.jobos.recorder.plist"
        full, empty = (plistlib.dumps(one, fmt=plistlib.FMT_BINARY) for one in ({"asked": 1}, {}))
        gone = f"The application's preferences are removed from {held.parent}."
        for before, later, said in ((empty, None, gone), (full, empty, gone), (full, None, ""),
                                    (b"no preferences", None, "")):
            def sleeps(_, later=later):
                if later is not None:
                    held.write_bytes(later)

            with self.subTest(before, later=later), \
                    mock.patch.object(uninstall, "GONE_SECONDS", 1), \
                    mock.patch.object(uninstall.time, "sleep", sleeps):
                self.app()
                self.put(held).write_bytes(before)
                report = self.step()
                self.assertEqual((held.exists(), gone in report.removed), (not said, bool(said)))
                self.assertEqual((report.left, report.kept), ([], [] if said else [
                    f"{held} stays, because macOS has not emptied it. `{uninstall._by_hand(held)}` "
                    "removes the application's preferences."]))
        self.app()
        self.app(self.macs / "JobOS.app")
        self.put(held).write_bytes(empty)
        self.step()
        self.assertTrue(held.exists(), "macOS was not asked, because of the other application")

    def test_the_locks_with_which_it_asked_for_its_permissions_go(self):
        """Each build that asks makes one, under the number of its program file, and writes nothing
        into it."""
        made = [self.put(self.temp / f"tech.jobos.asking.{number}", 0) for number in (431134, 7)]
        for name in ("tech.jobos.asking", "tech.jobos.asking.12a", "a.tech.jobos.asking.12",
                     "tech.jobos.asking.12/x", "tech.jobos.asking.13"):
            self.neighbor(made[0], name)
        self.put(self.temp / "tech.jobos.asking.12a", 0)
        thing = uninstall.Thing("empty files that the application left behind", self.temp)
        self.assertIn(thing, uninstall.look(self.dirs).removed)
        self.listed = self.another_home()
        report = self.removal(uninstall._remove_temporary)
        self.assertEqual((report.kept, report.removed), ([
            f"Empty files that the application left behind stay in {self.temp} for "
            f"{report.others}."], []))
        self.listed = []
        report = self.removal(uninstall._remove_temporary)
        self.assertEqual(report.removed, [
            f"The empty files that the application left behind are removed from {self.temp}."])
        self.assertEqual(sorted(path.name for path in self.temp.iterdir()), [
            "a.tech.jobos.asking.12", "tech.jobos.asking", "tech.jobos.asking.12",
            "tech.jobos.asking.12a", "tech.jobos.asking.13"])
        with mock.patch.object(uninstall.autostart, "_system", lambda: "linux"):
            self.put(made[0], 0)
            self.assertEqual(uninstall._locks_of_the_application(), [], "a Mac alone has them")

    def test_an_application_that_jobos_did_not_put_there_is_left(self):
        """One at another place, one with another identifier, and one in the Mac's own
        directory."""
        elsewhere = self.app(self.tmp / "own" / "JobOS.app")
        files.write_json(self.dirs.config / "recorder.json",
                         {"app": str(elsewhere / "Contents" / "MacOS" / "JobOS")})
        places = [elsewhere, self.app(self.macs / "JobOS.app"),
                  self.app(identifier="com.example.another")]
        self.assertEqual(self.step(), uninstall.Report())
        for place in places:
            self.assertEqual((place / "Contents" / "MacOS" / "JobOS").stat().st_size, 400)
        self.assertEqual((self.made(), self.opened), ([], []))

    def test_an_identifier_that_only_begins_or_ends_like_jobos_own_is_another(self):
        for identifier in ("tech.jobos.recorder2", "com.tech.jobos.recorder", "TECH.JOBOS.RECORDER",
                           "tech-jobos-recorder", ""):
            with self.subTest(identifier=identifier):
                self.app(identifier=identifier)
                self.assertEqual(self.step(), uninstall.Report())
                self.assertTrue(self.place.exists())

    def test_the_application_stays_for_another_home_and_while_the_recorder_does(self):
        self.app()
        build = self.put(self.place.parent / ".jobos-build-ab_9xy01" / "JobOS.swift")
        self.assertEqual(self.step(appears=True), uninstall.Report(kept=[
            f"{self.place} stays for {self.for_it()}, with what macOS allows it."]))
        self.listed = []
        self.assertEqual(self.step(still=["client"]), uninstall.Report(kept=[
            f"{self.place} and what was left of a build of the application in "
            f"{self.place.parent} stay with the recorder."]))
        self.assertTrue(self.place.exists() and build.exists())
        self.assertEqual((self.made(), self.opened), ([], []))
        self.step(still=["server"])
        self.assertFalse(self.place.exists() or build.exists())

    def test_a_build_that_holds_something_else_stays_whole_and_is_named(self):
        """The application that was there before the build is moved aside for a moment, and a
        build that is killed then leaves it there."""
        builds = self.place.parent
        for name, more, why in (
                ("00000001", "replaced/Contents/Info.plist",
                 "`replaced` in it is the application that was there before"),
                ("00000002", "mine.txt", "no build makes mine.txt in it"),
                ("00000003", "out/JobOS.app/Contents/Frameworks/x",
                 "no build makes out/JobOS.app/Contents/Frameworks in it"),
                ("00000004", "out/JobOS.app/Contents/Resources/x",
                 "no build makes out/JobOS.app/Contents/Resources/x in it"),
                ("00000005", "out/JobOS.app/Contents/MacOS/JobOS/x",
                 "no build makes out/JobOS.app/Contents/MacOS/JobOS in it")):
            with self.subTest(more):
                build = builds / f".jobos-build-{name}"
                for source in (*macos_build.SOURCES, more):
                    self.put(build / source)
                said = (f"{build}, which a build of the application left when it was ended, stays "
                        f"as it is: {why}.")
                self.assertIn(said, uninstall.look(self.dirs).notes)
                self.assertEqual(uninstall.look(self.dirs).removed, ())
                self.assertEqual(self.step(), uninstall.Report(kept=[said]))
                self.assertTrue((build / more).is_file() and (build / "build.sh").is_file())
                uninstall.shutil.rmtree(build)

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "makes links, and shuts one")
    def test_a_build_with_a_link_or_something_that_cannot_be_looked_at_stays(self):
        build = self.put(self.place.parent / ".jobos-build-ab_9xy01" / "build.sh").parent
        kept = self.put(self.tmp / "elsewhere" / "Info.plist")
        for link, to in (("Info.plist", kept), ("out", kept.parent)):
            with self.subTest(link):
                os.symlink(to, build / link)
                self.assertEqual(self.step().removed, [])
                self.assertTrue(kept.exists() and (build / "build.sh").exists())
                (build / link).unlink()
        (build / "out").mkdir(mode=0)
        report = self.step()
        self.assertEqual((report.removed, report.left), ([], []))
        self.assertTrue((build / "build.sh").exists())
        (build / "out").rmdir()
        self.assertEqual(len(self.step().removed), 1)
        self.assertFalse(build.exists())

    def test_everything_that_a_build_makes_goes(self):
        build = self.place.parent / ".jobos-build-ab_9xy01"
        for name in ("Info.plist", "Resources/JobOS.icns", "MacOS/JobOS", "MacOS/JobOS.cstemp",
                     "_CodeSignature/CodeResources"):
            self.put(build / "out" / "JobOS.app" / "Contents" / name)
        for name in (*macos_build.SOURCES, *macos_build.EARLIER_SOURCES):
            self.put(build / name)
        self.assertEqual(self.step().removed, ["What was left of a build of the application is "
                                               f"removed from {self.place.parent}."])
        self.assertFalse(build.exists())

    def test_the_permissions_stay_for_another_application_with_the_same_identifier(self):
        """macOS goes by the identifier, and would take them from both."""
        self.app()
        other = self.app(self.macs / "JobOS.app")
        said = (f"What macOS allows JobOS's application, and what that has noted, stays, because "
                f"{other} has the same identifier. `tccutil reset ScreenCapture "
                "tech.jobos.recorder`, `tccutil reset Microphone tech.jobos.recorder`, `tccutil "
                "reset AppleEvents tech.jobos.recorder`, `tccutil reset Accessibility "
                "tech.jobos.recorder` and `defaults delete tech.jobos.recorder` take it back from "
                "each of them.")
        plan = uninstall.look(self.dirs)
        self.assertIn(said, plan.notes)
        self.assertEqual([thing.what for thing in plan.removed], ["the application JobOS.app"])
        self.assertEqual(self.step(), uninstall.Report(removed=[f"{self.place} is removed."],
                                                       kept=[said]))
        self.assertEqual((self.made(), self.opened), ([], []))
        self.assertTrue(other.exists() and not self.place.exists())
        self.assertNotIn(said, uninstall.look(self.dirs).notes, "there is none of JobOS's any more")
        self.app()
        self.app(other, identifier="com.example.another")
        self.assertNotIn("What macOS allows", str(uninstall.look(self.dirs).notes))
        self.step()
        self.assertEqual(len(self.made()), len(self.RESETS) + 1)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_what_a_link_in_the_application_leads_to_tells_nothing(self):
        away = self.app(self.tmp / "away" / "JobOS.app")
        for link in ("Contents", "Contents/Info.plist"):
            with self.subTest(link):
                if link == "Contents":
                    self.place.mkdir(parents=True)
                else:
                    self.put(self.place / "Contents" / "MacOS" / "JobOS")
                os.symlink(away / link, self.place / link)
                self.assertEqual(self.step(), uninstall.Report())
                self.assertTrue(self.place.exists())
                (self.place / link).unlink()

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_one_application_under_two_names_is_one(self):
        """The settings can name the application of this account by another path to it. A link to it
        in the Mac's directory is a person's and stays, and holds no permission back."""
        self.app()
        os.symlink(self.home, self.tmp / "me")
        named = self.tmp / "me" / "Applications" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        files.write_json(self.dirs.config / "recorder.json", {"app": str(named)})
        self.assertEqual(uninstall._other_applications(uninstall._recorder_settings(self.dirs)), [])
        os.symlink(self.place, self.macs / "JobOS.app")
        self.assertEqual(uninstall._other_applications(None), [self.macs / "JobOS.app"])
        self.assertEqual(self.step().removed, [
            f"{self.place} is removed, and macOS was told to forget what it allowed it."])
        self.assertTrue((self.macs / "JobOS.app").is_symlink())

    def test_an_application_of_the_persons_stays_in_a_directory_of_jobos_too(self):
        """The directory in which it is stays with it."""
        self.paired()
        place = self.app(self.dirs.state / "transcribe" / "acme-20260314T1015-0123" / "JobOS.app",
                         identifier="com.example.another")
        beside = self.put(place.parent / "far.wav")
        log = self.put(self.dirs.state / "server.log")
        files.write_json(self.dirs.config / "recorder.json",
                         {"app": str(place / "Contents" / "MacOS" / "JobOS")})
        plan = uninstall.look(self.dirs)
        self.assertIn(f"the application {place}", plan.foreign)
        self.assertIn(f"{place.parent.name} in {place.parents[1]}", plan.others)
        with mock.patch.object(api.Api, "leave", return_value=api.TOLD):
            self.uninstall("--yes", "--delete-data")
        self.assertTrue(beside.exists() and (place / "Contents" / "MacOS" / "JobOS").exists())
        self.assertFalse(log.exists())

    def test_on_another_system_there_is_none(self):
        self.app()
        with mock.patch.object(uninstall.autostart, "_system", lambda: "linux"):
            self.assertEqual(self.step(), uninstall.Report())
        self.assertTrue(self.place.exists())


class Agents(Shared):
    def step(self):
        plan, report = uninstall.look(self.dirs), uninstall.Report()
        self.terminal = mock.Mock()
        uninstall._leave_agents(plan, report, self.terminal)
        return report

    def state(self, home):
        """What of JobOS and of the person's an agent has."""
        plugins = json.loads((home / "settings.json").read_text(encoding="utf-8"))["plugins"]
        jobs = json.loads((home / "cron.json").read_text(encoding="utf-8"))
        return (plugins["enabled"], sorted(plugins["entries"]), [job["name"] for job in jobs],
                (home / "plugins" / "jobos").exists())

    GONE = (["another"], [], ["backup"], False)

    def test_without_the_command_the_plugin_stays_where_the_account_has_another_jobos(self):
        """Its settings tell whose it is, and `hermes` reads them."""
        home, listed = self.agent(), hermes.agents_file(self.dirs)
        self.listed = self.another_home()
        said = (f"The plugin stays in the Hermes agent at {home}: the `hermes` command was not "
                "found, and without it nothing tells whether the plugin is for this JobOS or for "
                f"{self.for_it()}. Once the command is there, `jobos uninstall` takes out what is "
                "for this one.")
        command, self.hermes, before = self.hermes, None, listing(home)
        plan = uninstall.look(self.dirs)
        self.assertIn(said, plan.notes)
        self.assertNotIn("the plugin of", str(plan.removed))
        report = self.step()
        self.assertEqual((report.removed, report.left, report.needed), ([], [said], [listed]))
        self.assertEqual(listing(home), before)
        self.uninstall("--yes", "--delete-data")
        self.assertEqual(listing(home), before)
        self.assertEqual(len(hermes.known_agents(self.dirs)), 1, "the next run finds it")
        self.hermes = command
        self.step()
        self.assertEqual(self.state(home), self.GONE)

    def test_without_the_command_the_files_go_where_there_is_no_other_jobos(self):
        home, self.hermes = self.agent(), None
        report = self.step()
        self.assertFalse((home / "plugins" / "jobos").exists())
        self.assertEqual(len(report.removed), 1)
        self.assertTrue(report.left[0].startswith("The `hermes` command was not found. "))

    def test_a_jobos_that_was_set_up_meanwhile_keeps_the_plugin_too(self):
        home, self.hermes = self.agent(), None
        report = self.removal(uninstall._leave_agents, mock.Mock(), appears=True)
        self.assertTrue((home / "plugins" / "jobos" / "plugin.yaml").exists())
        self.assertEqual((report.removed, len(report.left)), ([], 1))

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_a_home_that_was_named_in_two_spellings_has_one_plugin(self):
        """By a link, by its real place, and by its name alone from the directory that holds it. The
        agent was set up under one of them, on JobOS's list or by a JobOS that kept none, and the
        command runs under one."""
        for (first, then), listed in itertools.product(
                ((0, 0), (0, 1), (1, 0), (0, 2), (2, 0), (2, 2)), (True, False)):
            with self.subTest(set_up=first, removed=then, listed=listed):
                base = self.tmp / f"{first}{then}{listed}"
                (base / "disk").mkdir(parents=True)
                os.symlink(base / "disk", base / "way")
                self.here = base / "way"
                names = (self.here / "home", base / "disk" / "home", "home")
                with contextlib.chdir(self.here):
                    with self.copy(names[first]):
                        home = self.agent()
                        if not listed:
                            hermes.agents_file(self.dirs).unlink()
                    with self.copy(names[then]):
                        _, out, _ = self.uninstall("--yes", "--delete-data")
                self.assertEqual(self.state(home), self.GONE)
                self.assertIn(f"  the plugin of the Hermes agent at {home}, with its settings and "
                              "its daily job\n", out)
                self.assertIn(f"  The plugin's files are removed from {home}", out)
                self.assertNotIn("another JobOS", out)
                self.assertEqual(os.listdir(base / "disk"), ["home"])
                self.assertEqual(os.listdir(base / "disk" / "home"), [])

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_the_plugin_of_another_jobos_stays_in_each_spelling_of_its_home(self):
        """One that is on the list all the same is told of and taken off it. One that is not is
        nowhere named."""
        (self.tmp / "disk").mkdir()
        os.symlink(self.tmp / "disk", self.tmp / "way")
        for name, listed in itertools.product(("way", "disk"), (True, False)):
            with self.subTest(name, listed=listed):
                with self.copy(self.tmp / name / "home"):
                    home = self.agent()
                    names = hermes.own_files(self.dirs)["token_file"]
                own = hermes.agents_file(self.dirs)
                on_it = {"home": str(home), "profile": None, "job": "acme"}
                files.write_json(own, [on_it] if listed else [])
                before = self.state(home)
                _, out, _ = self.uninstall("--yes")
                self.assertEqual((self.state(home), hermes.known_agents(self.dirs)), (before, []))
                said = (f"The Hermes agent at {home} works for another JobOS: its settings name "
                        f"{names}. Nothing was removed from it.")
                self.assertEqual((said in out, str(home) in out), (listed, listed))
                self.assertNotIn("Taking the plugin out", out)

    def test_the_plugin_leaves_each_agent_and_nothing_else_does(self):
        homes = [self.agent(), self.agent(self.agents / "profiles" / "acme-agent", "acme-agent")]
        beside = [self.neighbor(home / "plugins" / "jobos") for home in homes]
        report = self.step()
        self.assertEqual(report.needed, [])
        self.assertEqual([self.state(home) for home in homes], [self.GONE, self.GONE])
        self.whole(*beside)
        self.assertEqual(hermes.known_agents(self.dirs), [])
        self.assertTrue(hermes.agents_file(self.dirs).exists(), "it is asked about")
        self.assertEqual((len(report.removed), report.left), (8, []))
        self.assertEqual([call.args[0] for call in self.terminal.say.mock_calls], [
            f"Taking the plugin out of the Hermes agent at {home}." for home in homes])

    def test_an_agent_for_which_a_step_failed_is_named_and_stays_on_the_list(self):
        first, second = self.agent(), self.agent(self.agents / "profiles" / "acme-agent",
                                                 "acme-agent")
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            report = self.step()
        self.assertEqual(report.needed, [hermes.agents_file(self.dirs)] * 2)
        self.assertEqual([agent["home"] for agent in hermes.known_agents(self.dirs)],
                         [str(first), str(second)])
        self.assertEqual([said.rpartition("Once that")[2] for said in report.left], [
            " is put right, `jobos uninstall` or `jobos hermes remove` goes on with it.",
            " is put right, `jobos uninstall` or `jobos hermes remove --profile acme-agent` goes "
            "on with it."])
        self.assertTrue(report.left[0].startswith(
            f"The daily job `jobos-evening` of the Hermes agent at {first} is still there: "))
        report = self.step()
        self.assertEqual((report.left, self.state(first)), ([], self.GONE))

    def test_the_list_that_is_made_for_a_moment_leaves_no_directory_behind(self):
        """Its directory was not there. Where a role keeps its files, no later step looks for a
        directory that is empty."""
        home = self.agent()
        shutil.rmtree(self.dirs.config)
        report = self.step()
        self.assertEqual((report.needed, report.left, self.state(home)), ([], [], self.GONE))
        self.assertFalse(self.dirs.config.exists())

    def test_an_agent_that_is_not_on_the_list_is_reached_too(self):
        home = self.agent()
        hermes.agents_file(self.dirs).unlink()
        self.assertEqual(self.step().left, [])
        self.assertEqual(self.state(home), self.GONE)
        self.assertFalse(hermes.agents_file(self.dirs).exists(), "the command made it for a moment")

    def test_an_agent_that_is_not_on_the_list_is_written_onto_it_before_anything_is_done(self):
        """Its settings can be gone when a later step fails, and nothing else tells that the agent
        had the plugin."""
        home = self.agent()
        hermes.agents_file(self.dirs).unlink()
        asked, remove = [], hermes.remove

        def removes(dirs, agent):
            asked.append(hermes.known_agents(dirs))
            return remove(dirs, agent)

        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}), \
                mock.patch.object(hermes, "remove", removes):
            self.assertEqual(len(self.step().left), 1)
        self.assertEqual([[agent["home"] for agent in listed] for listed in asked], [[str(home)]])
        report = self.step()
        self.assertEqual((report.left, self.state(home)), ([], self.GONE))

    def test_an_agent_that_cannot_be_written_onto_it_is_left_as_it_is(self):
        """As on a full disk. Nothing would tell of it once a step had failed. The command goes on
        with the rest and says what stays."""
        home, listed = self.agent(), hermes.agents_file(self.dirs)
        listed.unlink()
        before, write = self.state(home), files.write_json

        def writes(path, *rest, **how):
            if Path(path) == listed:
                raise OSError(errno.ENOSPC, "No space left on device", str(path))
            write(path, *rest, **how)

        with mock.patch.object(files, "write_json", writes):
            report = self.step()
            status, out, _ = self.uninstall("--yes")
        self.assertEqual((report.removed, self.state(home), status), ([], before, 1))
        [said] = report.left
        self.assertEqual(said, f"The plugin stays in the Hermes agent at {home}, because the agent "
                               f"could not be written onto JobOS's list first: {listed} cannot be "
                               "used: No space left on device. Once that is put right, `jobos "
                               "uninstall` goes on with it.")
        self.assertIn(f"  {said}\n", out)
        self.assertNotIn("The command could not go on", out)
        self.assertFalse(self.terminal.say.called, "nothing is taken out of it")

    def test_a_list_that_is_damaged_is_not_written_and_stays(self):
        home, path = self.agent(), hermes.agents_file(self.dirs)
        for held in ("{", "{}", "7", '["x"]', '[{"home": "somewhere"}]'):
            with self.subTest(held):
                self.agent()
                path.write_text(held, encoding="utf-8")
                self.assertEqual([agent["home"] for agent in uninstall.look(self.dirs).agents],
                                 [str(home)], "the one that `hermes` uses is found without it")
                self.assertEqual(self.step().needed, [path])
                self.assertEqual(path.read_text(encoding="utf-8"), held)

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_a_link_to_the_list_keeps_the_plugin_and_is_said_before(self):
        home, path = self.agent(), hermes.agents_file(self.dirs)
        before, there = self.state(home), self.tmp / "agents of mine.json"
        path.rename(there)
        os.symlink(there, path)
        held, plan = there.read_bytes(), uninstall.look(self.dirs)
        said = (f"The plugin stays in the Hermes agent at {home}: taking it out changes JobOS's "
                f"list of agents, and {path} is a link. `jobos hermes remove` takes it out.")
        self.assertIn(said, plan.notes)
        self.assertNotIn("the plugin of the Hermes agent", str(plan.removed))
        self.assertEqual(self.step().left, [said])
        self.assertEqual((self.state(home), there.read_bytes(), path.is_symlink()),
                         (before, held, True))
        there.write_text("[]", encoding="utf-8")
        self.hermes = None
        self.assertNotIn("The plugin stays", str(uninstall.look(self.dirs).notes))


class Pictures(Shared):
    """The pictures of the recorded screen that a Hermes agent looked at. They lie below its home,
    where Hermes gives its tools a temporary directory, and only the plugin has ever removed any."""

    NAMES = ("acme/c_0123456789ab-1773483300.jpg", "acme/screen-1773483300.4711.tmp",
             "screen-1773483300.jpg")

    def looked_at(self, home, *names):
        """An agent has looked at pictures. Returns the directory that holds them, and them."""
        top = home / "cache" / "scratch" / "jobos-screens"
        return top, [self.put(top / name, 20) for name in names or self.NAMES]

    @staticmethod
    def goes(top):
        """How the plan names three of them."""
        return f"  pictures of the recorded screen that an agent looked at, 60 bytes in {top}\n"

    def stay(self, home):
        return (f"Pictures of the recorded screen that the Hermes agent at {home} looked at stay "
                f"in {home / 'cache' / 'scratch' / 'jobos-screens'}.")

    def test_they_go_with_the_plugin_from_each_agent_and_from_the_terminals_directory(self):
        """What is a picture is told as in the temporary directory of this command."""
        homes = [self.agent(), self.agent(self.agents / "profiles" / "acme-agent", "acme-agent")]
        tops, seen = zip(*map(self.looked_at, homes))
        here = [self.put(self.temp / "jobos-screens" / name, 20) for name in self.NAMES]
        beside = [self.neighbor(seen[0][0], "holiday.jpg"), self.neighbor(tops[0], "mine.txt"),
                  self.neighbor(tops[0] / "My Photos" / "x", "screen-1773483300.jpg")]
        status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, len(self.became)), (0, 1))
        self.assertEqual([one for one in (*seen[0], *seen[1], *here) if one.exists()], [])
        self.whole(*beside)
        self.assertEqual([top.exists() for top in tops], [True, False], "nothing is in the other")
        self.assertTrue(tops[1].parent.is_dir(), "it is Hermes's")
        plan, _, summary = out.partition("JobOS is removed from this computer")
        for top in (*tops, self.temp / "jobos-screens"):
            self.assertIn(self.goes(top), plan)
            self.assertIn(f"  The pictures that an agent looked at are removed from {top / 'acme'} "
                          f"and {top}.\n", summary)

    def test_they_go_with_the_plugin_also_where_the_pairing_stays(self):
        """The agent is off JobOS's list then, and no later run would find them. What is in the
        terminal's directory waits for the roles, and that is said."""
        home, here = self.agent(), self.put(self.temp / "jobos-screens" / self.NAMES[0])
        top, seen = self.looked_at(home)
        self.paired()
        with mock.patch.object(leaving, "leave", side_effect=PermissionError(13, "x", "/x")):
            status, out, _ = self.uninstall("--yes")
        self.assertEqual((status, hermes.known_agents(self.dirs)), (1, []))
        self.assertEqual((any(one.exists() for one in seen), here.exists()), (False, True))
        self.assertIn(self.goes(top), out)
        self.assertIn("\n  Pictures of the recorded screen that an agent looked at stay in "
                      f"{self.temp / 'jobos-screens'}.\n", out)

    def test_they_stay_where_the_plugin_does(self):
        """It can be another JobOS's, or it is, or Hermes does not switch it off."""
        for number, why in enumerate(("cannot be told", "another's", "stays on")):
            home = self.tmp / f"agent {number}"
            with self.subTest(why), self.copy(self.tmp / f"copy {number}"):
                with self.copy(self.tmp / "another") if why == "another's" else (
                        contextlib.nullcontext()):
                    self.agent(home, f"agent-{number}")
                files.write_json(hermes.agents_file(self.dirs), [
                    {"home": str(home), "profile": f"agent-{number}", "job": "acme"}])
                _, seen = self.looked_at(home)
                self.listed = self.another_home() if why == "cannot be told" else []
                command = self.hermes
                self.hermes = None if why == "cannot be told" else [
                    *command[:1], str(self.speaks_for(home))]
                with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "plugins disable"}
                                     if why == "stays on" else {}):
                    status, out, _ = self.uninstall("--yes")
                self.hermes = command
                self.assertTrue(all(one.exists() for one in seen))
                self.assertTrue((home / "plugins" / "jobos" / "plugin.yaml").exists())
                # Where it cannot be told nothing goes now, and nothing is tried.
                self.assertEqual((status, out.startswith("Nothing of JobOS can be removed from"),
                                  out.endswith(f"`{uninstall._jobos('uninstall')}` goes on.\n")),
                                 {"cannot be told": (1, True, True), "another's": (0, False, False),
                                  "stays on": (1, False, False)}[why])
                plan, _, summary = out.partition("\nJobOS is ")
                self.assertEqual(f"\n  {self.stay(home)}\n" in summary, why != "cannot be told")
                self.assertEqual(f"\n{self.stay(home)}\n" in plan, why != "stays on")
                self.assertEqual("  pictures of the recorded screen" in plan, why == "stays on")
                self.assertNotIn("The pictures that an agent looked at are removed", out)

    def speaks_for(self, home):
        """A `hermes` that has one agent, whichever name it is given."""
        path = home / "hermes.py"
        path.write_text(f"import os\nos.environ['FAKE_HERMES_ROOT'] = {str(home)!r}\n"
                        + STOCK.replace('root / "profiles" / name', "root"), encoding="utf-8")
        return path

    @unittest.skipUnless(os.name == "posix", "makes links")
    def test_nothing_goes_behind_a_link_and_that_is_said(self):
        for number, name in enumerate(("cache", "cache/scratch", "cache/scratch/jobos-screens",
                                       "cache/scratch/jobos-screens/acme")):
            with self.subTest(name), self.copy(self.tmp / f"copy {number}"):
                cache = self.agents / "cache"
                cache.unlink() if cache.is_symlink() else shutil.rmtree(cache, ignore_errors=True)
                home, disk = self.agent(), self.tmp / f"disk {number}"
                self.looked_at(home, self.NAMES[0])
                link = home / name
                link.rename(disk)
                os.symlink(disk, link)
                before = listing(disk)
                _, out, _ = self.uninstall("--yes")
                self.assertEqual((listing(disk), link.is_symlink()), (before, True))
                said = (f"{link} is a link to {os.path.realpath(disk)}. Pictures of the recorded "
                        f"screen that the Hermes agent at {home} looked at can be there, and "
                        "stay.\n")
                self.assertEqual(out.count(said), 0 if name.endswith("acme") else 2)
                self.assertNotIn("pictures of the recorded screen that an agent", out)

    def test_nothing_is_said_of_an_agent_that_has_looked_at_none(self):
        home = self.agent()
        (home / "cache" / "scratch").mkdir(parents=True)
        _, out, _ = self.uninstall("--yes")
        self.assertNotIn("pictures of the recorded", out)
        self.assertNotIn("The pictures that an agent", out)
        self.assertTrue((home / "cache" / "scratch").is_dir())

    def test_one_directory_is_named_once(self):
        """An agent runs this command, whose temporary directory is that of the agent then."""
        home = self.agent()
        top, seen = self.looked_at(home)
        with mock.patch.object(tempfile, "tempdir", str(top.parent)):
            _, out, _ = self.uninstall("--yes")
        self.assertEqual((out.count(self.goes(top)), any(one.exists() for one in seen)), (1, False))
        self.assertEqual(out.count("The pictures that an agent looked at are removed from "), 1)

    def test_what_stays_with_a_plugin_stays_in_the_terminals_directory_too(self):
        """The same, of an agent that works for another JobOS."""
        with self.copy(self.tmp / "another"):
            home = self.agent()
        files.write_json(hermes.agents_file(self.dirs), [
            {"home": str(home), "profile": None, "job": "acme"}])
        top, seen = self.looked_at(home)
        with mock.patch.object(tempfile, "tempdir", str(top.parent)):
            _, out, _ = self.uninstall("--yes")
        self.assertTrue(all(one.exists() for one in seen))
        self.assertEqual((out.count(self.stay(home)), self.goes(top) in out), (2, False), out)

    def test_they_go_with_the_plugin_also_where_something_else_of_it_is_left(self):
        home = self.agent()
        _, seen = self.looked_at(home)
        with mock.patch.dict(os.environ, {"FAKE_HERMES_FAILS": "cron remove"}):
            status, out, _ = self.uninstall("--yes")
        self.assertFalse((home / "plugins" / "jobos").exists())
        self.assertEqual((status, any(one.exists() for one in seen)), (1, False))
        self.assertNotIn(self.stay(home), out)

    @unittest.skipUnless(os.name == "posix", "makes a link")
    def test_a_link_behind_which_are_no_pictures_is_not_told_of(self):
        home, disk = self.agent(), self.tmp / "disk"
        disk.mkdir()
        os.symlink(disk, home / "cache")
        self.assertNotIn(f"{home / 'cache'} is a link", self.uninstall("--yes")[1])

    @unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "needs a directory that is shut")
    def test_they_stay_with_a_plugin_that_this_account_cannot_look_into(self):
        """And the rest of JobOS goes, as beside every agent that the plugin stays in. The agent
        stays on JobOS's list, for the next run. It is not taken for one that is gone."""
        work = self.agents / "profiles" / "work"
        for number, (home, shut) in enumerate((
                (self.agents, self.agents / "plugins" / "jobos"),
                (self.agents, self.agents / "plugins"), (work, work), (work, work.parent))):
            with self.subTest(shut), self.copy(self.tmp / f"home {number}"):
                self.agent(home, "work" if home == work else None)
                _, seen = self.looked_at(home)
                log = self.put(self.dirs.state / "server.log")
                shut.chmod(0)
                self.addCleanup(shut.chmod, 0o700)
                status, out, _ = self.uninstall("--yes")
                shut.chmod(0o700)
                self.assertEqual((status, log.exists(), all(one.exists() for one in seen)),
                                 (1, False, True), out)
                self.assertIn(f"  Nothing was removed from the Hermes agent at {home}, because the "
                              "plugin cannot be looked for there: Permission denied. Once that is "
                              "put right, ", out)
                self.assertEqual([one["home"] for one in hermes.known_agents(self.dirs)],
                                 [str(home)])
                if home != work:        # whether there are any there, nobody can tell
                    self.assertIn(self.stay(home), out)

    def test_where_the_pictures_of_other_agents_lie_is_said_where_there_can_be_one(self):
        said = ("Pictures of the recorded screen that another Hermes agent looked at are not in "
                "this plan: they lie in cache/scratch/jobos-screens below the home of that agent, "
                "or in jobos-screens in the temporary directory that it was started with.")
        command = self.hermes
        for there, listed, is_said in ((True, False, True), (False, True, True),
                                       (False, False, False)):
            with self.subTest(hermes=there, agent=listed):
                files.remove(hermes.agents_file(self.dirs))
                self.hermes = command
                if listed:
                    self.agent()
                self.hermes = command if there else None
                self.assertEqual(said in uninstall.look(self.dirs).notes, is_said)


if __name__ == "__main__":
    unittest.main()
