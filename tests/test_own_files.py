"""`jobos.own_files`: what JobOS writes into its three directories, and what is in them now."""

import ast
import contextlib
import os
import re
import socket
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import jobos
from jobos import files, own_files, paths, ring, uninstall
from jobos.client import pairing
from jobos.client.recorder import macos_sign
from jobos.own_files import Class, Kind
from jobos.server import transcribe

SEGMENT = "v-20260314T101500.mkv"
CLIENT = "c_0123456789ab"
BUILD = "jobs/acme/downloads/3-0a1b2c3d.part"
"""The directory in which a file is built of a stretch."""

WORKING = {
    "state": {
        "what the running server wrote about itself": "server.json",
        "the server's log": "server.log",
        "the older part of the server's log": "server.log.1",
        "the number of the process that writes the server's log": "server.log.pid",
        "the client's log": "client.log",
        "the older part of the client's log": "client.log.1",
        "the number of the process that writes the client's log": "client.log.pid",
        "the log of JobOS's icon": "icon.log",
        "the older part of the log of the icon": "icon.log.1",
        "the number of the process that writes the log of the icon": "icon.log.pid",
        "the recorder's log": "recorder.log",
        "the output of the program that makes a transcript": "transcribe.log",
        "the sound of a recording, in the working directory of its words":
            f"transcribe/{CLIENT}-a-20260314T101500.mkv/far.wav",
        "what the recognizer keeps there in a directory of its own":
            f"transcribe/{CLIENT}-a-20260314T101500.mkv/own/cache.bin",
        "the sound of a whole meeting, as an older JobOS heard it":
            "transcribe/acme-20260314T1015-0123/far.wav",
        "a picture in the working directory of the words on the screen": "screen-text/001.jpg",
        "what the process that hears a call is told": "live/task.json",
        "a copy of a recording that was made to be played":
            "play/jobos-play-acme-1773483300-ab_9xy01.mp4",
        "the first picture that the setup shows": "acme-20260314T101500.jpg",
        "the flag of a paired computer": "paired",
        "the flag of a pause": "paused",
        "when the person has resumed last": "resumed",
        "whom the ring was recorded for": "recorded-for.json",
        "which ring the recorder has claimed": "recorder-ring.json",
        "what the uploader has delivered": "uploaded.json",
        "since when the server has not answered": "unanswered.json",
        "that the server does not take the log of the windows": "untaken.json",
        "a request to the uploader": "deliver-now.request",
        "a request to the recorder": "close-film.request",
        "the same as an older JobOS wrote it": "first-film.request",
        "the last pass of the reader of chats": "reader-status.json",
        "the lock of a session of the reader": "reader/jobos-acme/recorder.lock",
        "the picture of a chat page": "reader/jobos-0a1b2c3d4e5f/frame-ab12cd34/frame.jpg",
        "the last report of the capture module": "capture.json",
        "what is left out of the pictures on this system": "front/list.json",
        "what the last look at the windows has found": "front/now.json",
        "what the last look at who uses the sound has found": "front/sound.json",
        "what there is to say of the screens": "front/screens.json",
        "what the icon has told of the screens": "front/screens-told.json",
        "since when the list of what is left out counts on GNOME": "front/counted.json",
        "what the icon has told of that": "front/counted-told.json",
        "since when several screens are recorded": "several-screens.json",
        "what the icon says of itself": "front/icon.json",
        "which replies the icon has said to be ready": "front/replies.json",
        "the lock of the icon": "front/icon.lock",
        "the picture beside the icon's notifications on Windows": "front/icon.png",
        "a request to ask for the screen": "allow-screen.request",
        "the desktop's permission to go on without asking": "portal-token",
        "one for each set of screens": "portal-tokens.json",
        "the deletions that are not finished": "deletions.json",
        "the lock of that list": "deletions/recorder.lock",
        "the lock that keeps the ring as it is": "ring-kept/recorder.lock",
        "the journal of an update": "update.json",
        "the window in which an update goes on": "update.window",
        "what the helper application was built from": "helper.json",
        "what the last look for a newer JobOS found": "newer.json",
        "what a person was told of the recording": "told.json",
        "that a start has closed the directories on Windows": "closed.json",
        "that JobOS has switched KDE's rule for notifications off": "plasma-rule.json",
        "what JobOS has entered into AI agents": "agent-entries.json",
    },
    "config": {
        "the certificate of a Mac, with its key": "signing/jobos-signing.keychain-db",
        "the password of that file": "signing/password",
        "the list of keychains in the home directory of `codesign`":
            "signing/home/Library/Preferences/com.apple.security.plist",
        "the key, in the directory of a making that was ended": "signing/.new-ab_9xy01/key.pem",
        "the file that finds out whether the disk has room": ".signing-room",
    },
    "data": {
        "how the recorder does": "ring/status.json",
        "how much sound each side of a recording has": "ring/tracks.json",
        "the lock of the ring": "ring/recorder.lock",
        "the list by which the pictures of a build are joined": f"{BUILD}/picture.txt",
        "the list of its sound": f"{BUILD}/sound.txt",
        "what a program of a build has found": f"{BUILD}/out",
        "what such a program has complained of": f"{BUILD}/said",
    },
}

PAIRING = {"config": {"the pairing": "client.json",
                      "the switch of the reader of chats": "reader.json"}}

SETTINGS = {"config": {"the server's settings": "server.json",
                       "the recorder's settings": "recorder.json",
                       "the key to the server": "owner-token",
                       "the agents that have the plugin": "agents.json",
                       "whether JobOS looks for a newer one": "look.json",
                       "what the person has left out of the recording": "leave-out.json"}}

RECORDS = {"data": {
    "the records": "server.db",
    "the log of the database": "server.db-wal",
    "the index of that log": "server.db-shm",
    "the journal of the database": "server.db-journal",
    "a copy that an update made": "server.db.before-0.0.1",
    "a copy of a version with a commit": "server.db.before-0.0.1-7f424b4",
    "a second copy of the same version": "server.db.before-0.0.1-7f424b4-2",
    "a copy that was not made to its end": "server.db.before-0.0.1.tmp",
    "what SQLite keeps beside such a copy": "server.db.before-0.0.1.tmp-journal",
}, "state": {
    "the count of a request to a model, which waits for the server": f"usage/{'0a' * 16}.json",
    "one that was not written to its end": f"usage/{'0a' * 16}.tmp",
    "one that the server could not read": f"usage/{'0a' * 16}.odd",
    "how many wait": "usage/waiting",
    "how many could not be written": "usage/dropped",
    "how many were of no job that could be told": "usage/unattributed",
}}

RECORDINGS = {"data": {
    "a recording in the ring": f"ring/{SEGMENT}",
    "the sound of the ring": "ring/a-20260314T101500.mkv",
    "a recording in the archive": f"jobs/acme/recordings/{CLIENT}/20260314/{SEGMENT}",
    "a transcript": "jobs/acme/meetings/20260314T1015-0123.json",
    "the text of a transcript": "jobs/acme/meetings/20260314T1015-0123456789ab.txt",
    "an upload that is not finished": f"incoming/{CLIENT}/{SEGMENT}.0123456789abcdef.part",
    "a recording of an earlier pairing": f"set-aside/20260313T080000-globex/{SEGMENT}",
    "one of a pairing that nobody noted": f"set-aside/20260313T080000-unknown/{SEGMENT}",
    "a file that was built of a stretch": "jobs/acme/downloads/3-1.mp4",
    "a piece of one that is being built": f"{BUILD}/p0000.mp4",
    "one that is not in its place yet": f"{BUILD}/1.mp4",
}, "state": {
    "the log of the windows, which waits for the server": "front/w-20260314T101500.jsonl",
}}

OWN = {Class.WORKING: WORKING, Class.PAIRING: PAIRING, Class.SETTINGS: SETTINGS,
       Class.RECORDS: RECORDS, Class.RECORDINGS: RECORDINGS}
"""Everything that JobOS writes into the three directories, with an example of each form."""

WRITTEN_ANEW = {
    "state": ("server.json", "server.log.pid", "client.log.pid", "acme-20260314T101500.jpg",
              "paired", "paused", "resumed", "recorded-for.json", "recorder-ring.json",
              "uploaded.json", "unanswered.json", "untaken.json", "deliver-now.request",
              "reader-status.json", "close-film.request",
              "capture.json", "front/list.json", "front/now.json", "front/sound.json",
              "front/screens.json", "several-screens.json",
              "front/icon.json", "front/replies.json", "front/icon.png", "icon.log.pid",
              "allow-screen.request", "portal-token", "portal-tokens.json", "deletions.json",
              "update.json",
              "helper.json", "newer.json", "told.json", "closed.json", "plasma-rule.json",
              "agent-entries.json"),
    "data": ("ring/status.json", "ring/tracks.json", "jobs/acme/meetings/20260314T1015-0123.json",
             "jobs/acme/meetings/20260314T1015-0123.txt"),
    "config": ("client.json", "reader.json", "owner-token", "agents.json", "look.json",
               ".signing-room", "leave-out.json"),
}
"""What is replaced in one step, so that a program which ends in the middle leaves another file."""

NOT_OWN = {
    "state": ("notes.txt", "server.log.2", "server.log.old", "status.json", "paired ", "paired\n",
              "my-paired", "my-20260314.jpg", "acme-20260314T101500.png", "transcribe/notes.txt",
              "transcribe/acme/far.wav", "reader/notes.txt", "reader/mine/recorder.lock",
              "deletions/notes.txt", "server.db", "recorder.json", "portal-token.bak",
              "list.json", "now.json", "front/notes.txt", "front/leave-out.json",
              "w-20260314T101500.jsonl", "front/w-20260314.jsonl", "front/w-notes.jsonl",
              "front/w-20260314T101500.jsonl.ab_9xy01.tmp",
              "leave-out.json", "icon.json", "icon.lock", "icon.png", "icon.log.2",
              "front/icon.log",
              "recorder.log.ab_9xy01.tmp", "jobs/acme/notes.txt", "play/holiday.mp4",
              "play/jobos-play-1773483300-ab_9xy01.mp4", "play/jobos-play-acme-1773483300-cut.mp4",
              "jobos-play-acme-1773483300-ab_9xy01.mp4", "usage/notes.txt", "usage/0a0a.json",
              f"usage/{'0A' * 16}.json", f"usage/{'0a' * 16}.json.bak", "usage/waiting.txt",
              "waiting", f"{'0a' * 16}.json"),
    "data": ("notes.txt", "server.db.bak", "server.db.before-lunch", "server.db2",
             "my-server.db", "ring/notes.txt", "ring/recorder.lock.ab_9xy01.tmp", "status.json",
             "ring/below/status.json", "jobs/notes.txt", "jobs/acme/notes.txt",
             "jobs/Acme Ltd/meetings/20260314T1015-0123.txt", "jobs/acme/meetings/notes.txt",
             "jobs/acme/downloads/notes.txt", "jobs/acme/downloads/holiday.mp4",
             "jobs/acme/downloads/0-1.mp4", "jobs/acme/downloads/3-1.txt",
             "jobs/acme/downloads/mine.part/1.mp4", f"{BUILD}/notes.txt", f"{BUILD}/3-1.mp4",
             "jobs/acme/recordings/notes.txt", f"jobs/acme/recordings/{CLIENT}/notes.txt",
             f"jobs/acme/recordings/{CLIENT}/20260314/notes.txt",
             f"incoming/{CLIENT}/notes.txt", f"incoming/{CLIENT}/{SEGMENT}.part",
             f"incoming/mine/{SEGMENT}.0123456789abcdef.part", "set-aside/notes.txt",
             "set-aside/20260313T080000-globex/notes.txt", "logs/server.log", "paired"),
    "config": ("notes.txt", "server.json.bak", "server.json.ab_9xy01.tmp",
               "recorder.json.ab_9xy01.tmp", "client.json.ab_9xy01.tmp.bak",
               "client.json.short.tmp", "clients.json", "server.db", "below/client.json"),
}
"""Files of a person, some under a name that is near to one of JobOS's or is one elsewhere."""

placed_one_by_one = unittest.skipUnless(
    paths.dirs({"XDG_DATA_HOME": os.path.abspath("/x")}, home="/h").data.parent
    == Path(os.path.abspath("/x")), "only on Linux do variables place the directories one by one")

makes_links = unittest.skipUnless(os.name == "posix", "makes links")


class Walk(unittest.TestCase):
    """Three directories below a temporary one."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.placed()

    def placed(self, **where):
        """Put the three directories at these places below the temporary one, each that is not
        named at the place under its own name."""
        self.dirs = paths.Dirs(**{name: self.tmp / where.get(name, name)
                                  for name in ("config", "data", "state")})

    def put(self, path, size=10):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x01" * size)
        return str(path)

    def link(self, path, target):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, path)
        return str(path)

    def listed(self):
        """The entries by their paths. Each path is there once."""
        found = own_files.walk(self.dirs)
        by_path = {entry.path: entry for entry in found}
        self.assertEqual(len(by_path), len(found), "a path is on the list twice")
        return by_path

    def classes(self):
        return {path: entry.what for path, entry in self.listed().items()}

    def everything(self):
        """One of each thing that JobOS writes, by path, with its class."""
        return {self.put(getattr(self.dirs, place) / name): what
                for what, group in OWN.items() for place, things in group.items()
                for name in things.values()}


NOT_WRITTEN = {"password_managers.json", "private_windows.json", "metadata.json", "frame.jpg"}
"""Names of files in the client's modules that none of them writes into the three directories by
that name: the two lists that come with JobOS, what an extension of GNOME has, and a picture in the
directory of a reader's session, whose files have every name."""


class Table(Walk):
    def test_each_thing_that_jobos_writes_has_its_class(self):
        made = self.everything()
        found = self.listed()
        for path, what in made.items():
            with self.subTest(path):
                self.assertEqual((found[path].what, found[path].kind), (what, Kind.FILE))
        # Every directory above them is JobOS's own, and nothing else is there.
        self.assertEqual({path for path, entry in found.items() if entry.own},
                         {str(above) for path in made for above in Path(path).parents
                          if above.is_relative_to(self.tmp) and above != self.tmp})
        self.assertEqual(len(found), len(made) + sum(entry.own for entry in found.values()))

    def test_each_is_known_where_it_is_alone(self):
        for what, group in OWN.items():
            for place, things in group.items():
                for told, name in things.items():
                    with self.subTest(told, name=name), \
                            tempfile.TemporaryDirectory(dir=self.tmp) as alone:
                        self.placed(**{place: Path(alone) / place})
                        path = self.put(getattr(self.dirs, place) / name)
                        self.assertEqual(self.classes()[path], what)

    def test_what_a_program_leaves_that_ends_while_it_replaces_a_file_is_known_with_it(self):
        for place, names in WRITTEN_ANEW.items():
            for name in names:
                with self.subTest(place=place, name=name):
                    path = self.put(getattr(self.dirs, place) / name)
                    left = self.put(f"{path}.ab_9xy01.tmp")
                    found = self.classes()
                    self.assertEqual(found[left], found[path])
                    self.assertNotEqual(found[left], Class.UNKNOWN)

    def test_so_is_what_the_application_of_a_mac_leaves(self):
        """It has macOS write a file under the name of an unfinished one, with the number of its
        process. macOS writes it under a name of its own first, with more behind that."""
        front = self.dirs.state / "front"
        left = [self.put(front / f"now.json.00005164.tmp{more}")
                for more in ("", ".sb-f974af26-5r6w3E")]
        stays = [self.put(front / f"now.json.00005164.tmp{more}")
                 for more in (".sb-", ".sb-f974af26-5r6w3E.txt", ".mine", "-f974af26-5r6w3E")]
        found = self.classes()
        self.assertEqual({found[path] for path in left}, {Class.WORKING})
        self.assertEqual({found[path] for path in stays}, {Class.UNKNOWN})

    def test_what_is_left_of_one_file_is_removed_and_nothing_else(self):
        front = self.dirs.state / "front"
        gone = [self.put(front / f"now.json.{more}")
                for more in ("ab_9xy01.tmp", "00005164.tmp", "00005164.tmp.sb-f974af26-5r6w3E")]
        stays = [self.put(front / name) for name in (
            "now.json", "now.json.bak", "now.json.short.tmp", "list.json.ab_9xy01.tmp",
            "own.json.ab_9xy01.tmp", "now.json.00005164.tmp.sb-f974af26-5r6w3E.txt")]
        own_files.remove_unfinished(front / "now.json")
        self.assertEqual([os.path.exists(path) for path in (*gone, *stays)],
                         [False] * len(gone) + [True] * len(stays))
        own_files.remove_unfinished(self.dirs.state / "nowhere" / "now.json")

    def test_one_that_can_be_at_work_is_left_where_that_is_asked_for(self):
        """By its last change. A clock that was set back makes it a moment that is to come."""
        front, now = self.dirs.state / "front", time.time()
        for age, stays in ((0, True), (59, True), (61, False), (3600, False), (-3600, False)):
            with self.subTest(age):
                left = self.put(front / "now.json.ab_9xy01.tmp")
                os.utime(left, (now - age, now - age))
                with mock.patch.object(own_files.time, "time", lambda: now):
                    own_files.remove_unfinished(front / "now.json", older_than=60)
                    self.assertIs(os.path.exists(left), stays)
                    own_files.remove_unfinished(front / "now.json")
                    self.assertFalse(os.path.exists(left))

    def test_one_that_cannot_be_removed_keeps_no_other(self):
        front = self.dirs.state / "front"
        left = sorted(self.put(front / f"now.json.0000516{number}.tmp") for number in range(3))
        unlink = os.unlink

        def refuses(path, *more, **how):
            if os.path.basename(path) == os.path.basename(left[1]):
                raise PermissionError(13, "in use")
            unlink(path, *more, **how)

        with mock.patch.object(os, "unlink", refuses):
            own_files.remove_unfinished(front / "now.json")
        self.assertEqual([os.path.exists(path) for path in left], [False, True, False])

    def test_that_name_is_the_one_that_is_written(self):
        """`files.write_atomic` writes the file that `UNFINISHED` describes."""
        seen = []

        def replace(source, target):
            seen.append(os.path.basename(source))
            raise KeyboardInterrupt

        with mock.patch.object(os, "replace", replace), self.assertRaises(KeyboardInterrupt):
            files.write_atomic(self.dirs.state / "paired", "acme\n")
        self.assertRegex(seen[0], rf"\Apaired{own_files.UNFINISHED}\Z")

    def test_a_name_that_jobos_does_not_write_is_unknown(self):
        """Without JobOS's own files beside them. One of these names differs from that of such a
        file in its capitals alone, and on macOS and Windows both are one file."""
        made = [self.put(getattr(self.dirs, place) / name)
                for place, names in NOT_OWN.items() for name in names
                # Windows writes no name that ends with a blank or with the end of a line.
                if os.name != "nt" or name == name.strip()]
        found = self.listed()
        for path in made:
            with self.subTest(path):
                self.assertEqual((found[path].what, found[path].kind), (Class.UNKNOWN, Kind.FILE))

    def test_a_directory_that_jobos_does_not_make_is_unknown_and_what_is_in_it(self):
        for name in ("mine", "jobos-mine", ".jobos", "ring-2"):
            path = self.put(self.dirs.data / name / "status.json")
            found = self.listed()
            above = found[str(Path(path).parent)]
            self.assertEqual((found[path].what, above.what, above.own),
                             (Class.UNKNOWN, Class.UNKNOWN, False))
            os.unlink(path)
            os.rmdir(self.dirs.data / name)

    def test_a_directory_under_the_name_of_a_file_is_unknown_and_so_the_other_way_round(self):
        inside = self.put(self.dirs.state / "server.log" / "paired")
        others = [self.put(self.dirs.state / "transcribe"), self.put(self.dirs.data / "ring"),
                  self.put(self.dirs.data / "passes"),
                  self.put(self.dirs.state / "reader" / "jobos-acme")]
        found = self.classes()
        for path in (inside, str(self.dirs.state / "server.log"), *others):
            self.assertEqual(found[path], Class.UNKNOWN, path)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "makes a pipe")
    def test_what_is_no_file_under_the_name_of_one_is_unknown(self):
        self.dirs.state.mkdir()
        os.mkfifo(self.dirs.state / "server.log")
        os.mkfifo(self.dirs.state / SEGMENT)
        for name in ("server.log", SEGMENT):
            entry = self.listed()[str(self.dirs.state / name)]
            self.assertEqual((entry.what, entry.kind), (Class.UNKNOWN, Kind.OTHER))

    def test_a_recording_is_one_wherever_it_lies(self):
        for name in ("config", "state", "data", "state/logs/older", "data/jobs/acme", "data/mine",
                     "state/transcribe", f"data/incoming/{CLIENT}"):
            with self.subTest(name):
                self.assertEqual(self.classes().get(self.put(self.tmp / name / SEGMENT)),
                                 None)
                self.assertEqual(self.classes()[str(self.tmp / name / SEGMENT)],
                                 Class.RECORDINGS)

    def test_a_file_whose_digits_are_no_date_is_no_recording(self):
        name = "v-20261314T101500.mkv"
        self.assertIsNone(ring.parse_name(name))
        path = self.put(self.dirs.data / "ring" / name)
        self.assertEqual(self.classes()[path], Class.UNKNOWN)

    def test_what_the_passes_keep_is_theirs_whatever_its_name_is(self):
        kept = [self.put(self.dirs.data / "passes" / name)
                for name in ("minutes/answers.json", f"minutes/{SEGMENT}", "minutes/server.log",
                             "status.json", "minutes/below/further/notes.txt")]
        found = self.listed()
        for path in (*kept, str(self.dirs.data / "passes"),
                     str(self.dirs.data / "passes" / "minutes")):
            self.assertEqual((found[path].what, found[path].own), (Class.PASSES, False), path)

    def test_the_size_of_a_file_and_the_directory_above_it_are_told(self):
        path = self.put(self.dirs.data / "ring" / SEGMENT, 1234)
        entry = self.listed()[path]
        self.assertEqual((entry.size, entry.top), (1234, str(self.dirs.data)))
        self.assertEqual(self.listed()[str(self.dirs.data / "ring")].size, 0)

    def test_no_name_is_missing_that_the_code_gives_a_file_in_the_three_directories(self):
        """The table is right as long as it has what the package writes. So the package's own
        lines are read, and each name that is put behind one of the directories is looked for."""
        wanted, known = {}, own_files.TABLE
        in_the_ring = next(row for row in known["data"] if row.fits("ring")).inside
        for source in sorted(Path(jobos.__file__).parent.rglob("*.py")):
            for place, name in re.findall(r"\b(config|data|state|root)\)* / \"([^\"]+)\"",
                                          source.read_text(encoding="utf-8")):
                if (place, name) not in ((("root", "config"), ("root", "data"),
                                          ("root", "state"))):
                    wanted.setdefault((place, name), source.name)
        self.assertGreater(len(wanted), 25)
        for (place, name), source in wanted.items():
            rows = known["data"] + in_the_ring if place == "root" else known[place]
            with self.subTest(place=place, name=name, source=source):
                self.assertTrue(any(row.fits(name) for row in rows),
                                f"{source} names {name} in the {place} directory")

    def test_no_name_is_missing_that_a_module_of_the_client_gives_a_file(self):
        """Most names of files are constants, and no line puts them behind one of the directories.
        So every text of the client's modules that has the form of such a name is looked for. One
        that is missing would be left behind by `jobos uninstall`, as no file of JobOS's."""
        def rows(those):
            for row in those:
                yield row
                yield from rows(row.inside or ())

        known = [row for place in own_files.TABLE.values() for row in rows(place)]
        front = next(row for row in own_files.TABLE["state"] if row.fits("front")).inside
        named, in_front = set(), set()
        for source in sorted(Path(pairing.__file__).parent.rglob("*.py")):
            for one in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
                name = getattr(one, "value", None) if isinstance(one, ast.Constant) else None
                if not isinstance(name, str) or not re.fullmatch(
                        r"[\w.-]+\.(?:json|jsonl|lock|png|jpg|request|txt|log)", name):
                    continue
                named.add(name)
                if any(row.fits(name) for row in front):
                    in_front.add(name)
                with self.subTest(name=name, source=source.name):
                    self.assertTrue(name in NOT_WRITTEN or any(row.fits(name) for row in known),
                                    f"{source.name} names {name}, which is in no row of the table")
        self.assertEqual(NOT_WRITTEN - named, set())
        # The recorder's settings can have this directory elsewhere, and the uninstall then tells
        # which of these are there. The picture is always in JobOS's own.
        self.assertEqual(in_front - {"icon.png"}, set(uninstall.FRONT_FILES))

    def test_a_name_that_the_code_puts_together_is_that_of_the_example(self):
        """Of what no line of the package names behind one of the three directories."""
        maker = transcribe.Maker.__new__(transcribe.Maker)
        maker.state = self.dirs.state
        keychain = self.dirs.config / macos_sign.DIRECTORY / macos_sign.KEYCHAIN
        for place, path in (
                (self.dirs.state, maker._work(CLIENT, "a-20260314T101500.mkv")),
                (self.dirs.state, pairing.resumed_note(pairing.paused_flag(self.dirs))),
                (self.dirs.config, keychain),
                (self.dirs.config, keychain.with_name(macos_sign.PASSWORD)),
                (self.dirs.config, macos_sign.Identity("", keychain).home)):
            with self.subTest(path=path.name):
                names = WORKING["state" if place == self.dirs.state else "config"].values()
                self.assertTrue(any(Path(name).is_relative_to(path.relative_to(place))
                                    for name in names), path)

    def test_a_pause_that_ends_while_its_flag_is_moved_aside(self):
        """`pairing.let_go` gives the flag another name for that moment. A recorder that is ended
        there leaves it."""
        flag, now = pairing.paused_flag(self.dirs), time.time()
        pairing.pause(flag, now + 10)
        with mock.patch.object(pairing.files, "remove", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            pairing.let_go(flag, now + 20)
        [left] = self.dirs.state.iterdir()
        self.assertNotEqual(left, flag)
        self.assertEqual(self.listed()[str(left)].what, Class.WORKING)


class Looked(Walk):
    """What the walk does in a directory that is not as it is expected."""

    def test_directories_that_are_not_there_hold_nothing(self):
        self.assertEqual(own_files.walk(self.dirs), [])

    def test_an_empty_directory_is_on_the_list(self):
        for name in ("ring", "jobs/acme/recordings"):
            (self.dirs.data / name).mkdir(parents=True)
        self.assertEqual({path: (entry.kind, entry.what is Class.UNKNOWN)
                          for path, entry in self.listed().items()},
                         {str(self.dirs.data / name): (Kind.DIRECTORY, False)
                          for name in ("", "ring", "jobs", "jobs/acme", "jobs/acme/recordings")})

    def test_a_directory_comes_before_what_is_in_it(self):
        self.everything()
        seen = set()
        for entry in own_files.walk(self.dirs):
            above = Path(entry.path).parent
            self.assertTrue(above == self.tmp or str(above) in seen, entry.path)
            seen.add(entry.path)

    def test_the_walk_changes_nothing(self):
        self.everything()
        before = {path: os.lstat(path) for path in self.listed()}
        own_files.walk(self.dirs)
        for path, info in before.items():
            now = os.lstat(path)
            self.assertEqual((now.st_mtime_ns, now.st_size, now.st_mode),
                             (info.st_mtime_ns, info.st_size, info.st_mode))

    @unittest.skipUnless(os.name == "posix" and os.getuid(), "asks the system to refuse")
    def test_a_directory_that_cannot_be_read_says_so(self):
        for name, what in (("jobs/acme", Class.RECORDINGS), ("mine", Class.UNKNOWN)):
            with self.subTest(name):
                self.put(self.dirs.data / name / "meetings" / "20260314T1015-0123.json")
                os.chmod(self.dirs.data / name, 0)
                self.addCleanup(os.chmod, self.dirs.data / name, 0o700)
                entry = self.listed()[str(self.dirs.data / name)]
                self.assertEqual((entry.what, entry.error), (what, os.strerror(13)))
        # What is there and cannot be asked for what it is, is named too.
        os.chmod(self.dirs.data / "mine", 0o400)
        entry = self.listed()[str(self.dirs.data / "mine" / "meetings")]
        self.assertEqual((entry.what, entry.kind, entry.error),
                         (Class.UNKNOWN, Kind.OTHER, os.strerror(13)))

    @unittest.skipUnless(os.name == "posix" and os.getuid(), "asks the system to refuse")
    def test_one_of_the_three_that_cannot_be_read_ends_the_look(self):
        self.dirs.config.mkdir(mode=0)
        self.addCleanup(os.chmod, self.dirs.config, 0o700)
        with self.assertRaises(PermissionError) as refused:
            own_files.walk(self.dirs)
        self.assertEqual(refused.exception.filename, str(self.dirs.config))

    def test_a_file_that_goes_meanwhile_is_left_out(self):
        path, stays = self.put(self.dirs.state / "paired"), self.put(self.dirs.state / "paused")
        looks = os.lstat

        def gone(asked, **more):
            if str(asked) == path:
                raise FileNotFoundError(2, "gone", asked)
            return looks(asked, **more)

        with mock.patch.object(os, "lstat", gone):
            self.assertEqual(set(self.listed()), {str(self.dirs.state), stays})


@makes_links
class Links(Walk):
    def is_a_link(self, path, target, instead):
        entry = self.listed()[path]
        self.assertEqual((entry.kind, entry.what, entry.leads_to, entry.instead),
                         (Kind.LINK, Class.LINK, os.path.realpath(target), instead))

    def test_a_link_is_an_entry_and_nothing_behind_it_is_on_the_list(self):
        elsewhere = self.tmp / "elsewhere"
        self.put(elsewhere / "status.json")
        self.put(elsewhere / SEGMENT)
        for name, instead in (("data/ring", Class.RECORDINGS), ("data/mine", None),
                              ("data/jobs/acme", Class.RECORDINGS),
                              ("data/passes", Class.PASSES),
                              ("state/reader", Class.WORKING),
                              ("state/transcribe/mine", None),
                              ("config/below", None)):
            with self.subTest(name):
                path = self.link(self.tmp / name, elsewhere)
                self.is_a_link(path, elsewhere, instead)
                self.assertFalse([one for one in self.listed()
                                  if one.startswith((path + os.sep, str(elsewhere)))])
                os.unlink(path)

    def test_a_link_in_the_place_of_a_file_says_whose_place_it_is_in(self):
        target = self.put(self.tmp / "elsewhere.json")
        for name, instead in (("config/client.json", Class.PAIRING),
                              ("config/server.json", Class.SETTINGS),
                              ("state/paused", Class.WORKING), ("data/server.db", Class.RECORDS),
                              (f"data/ring/{SEGMENT}", Class.RECORDINGS),
                              (f"state/mine/{SEGMENT}", Class.RECORDINGS),
                              ("state/client.json", None), ("config/mine.txt", None)):
            with self.subTest(name):
                self.is_a_link(self.link(self.tmp / name, target), target, instead)

    def test_a_link_that_leads_nowhere_is_one(self):
        self.is_a_link(self.link(self.dirs.state / "server.log", self.tmp / "gone"),
                       self.tmp / "gone", Class.WORKING)

    def test_a_link_changes_nothing_about_the_file_that_it_leads_to(self):
        """That file is at its own place, once, and has the class of that place."""
        records = self.put(self.dirs.data / "server.db")
        log = self.put(self.dirs.state / "server.log")
        for name, target in (("data/ring/status.json", records), ("config/client.json", records),
                             ("data/passes", self.dirs.state), ("config/logs", self.dirs.state)):
            self.link(self.tmp / name, target)
        found = self.classes()
        self.assertEqual((found[records], found[log]), (Class.RECORDS, Class.WORKING))
        self.assertEqual(sum(os.path.basename(path) == "server.log" for path in found), 1)

    def test_one_of_the_three_that_is_a_link_is_not_walked(self):
        for name, instead in (("config", Class.SETTINGS), ("data", Class.RECORDS),
                              ("state", Class.WORKING)):
            with self.subTest(name):
                elsewhere = self.tmp / f"disk-{name}"
                self.put(elsewhere / "server.log")
                path = self.link(self.tmp / name, elsewhere)
                self.is_a_link(path, elsewhere, instead)
                self.assertFalse([one for one in self.listed() if "server.log" in one])
        self.assertEqual(len(self.listed()), 3)

    def test_a_link_above_the_three_is_the_way_to_them(self):
        """As for an account whose home is on another disk."""
        disk = self.tmp / "disk"
        self.put(disk / "state" / "server.log")
        os.symlink(disk, self.tmp / "home")
        self.placed(**{name: f"home/{name}" for name in ("config", "data", "state")})
        self.assertEqual(self.classes()[str(self.dirs.state / "server.log")], Class.WORKING)

    def test_a_link_among_what_the_passes_keep_is_theirs(self):
        path = self.link(self.dirs.data / "passes" / "minutes" / "latest", self.tmp)
        entry = self.listed()[path]
        self.assertEqual((entry.kind, entry.what), (Kind.LINK, Class.PASSES))

    def test_what_the_system_marks_as_a_junction_is_a_link(self):
        """To Python a junction is a directory. The mark that Windows gives it tells."""
        elsewhere = self.tmp / "elsewhere"
        self.put(elsewhere / "status.json")
        path, looks = self.link(self.dirs.data / "ring", elsewhere), os.lstat

        def as_windows_does(asked, **more):
            found = looks(asked, **more)
            if not stat.S_ISLNK(found.st_mode):
                return found
            return SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_size=0, st_dev=found.st_dev,
                                   st_ino=found.st_ino, st_reparse_tag=0xA0000003)

        with mock.patch.object(os, "lstat", as_windows_does):
            self.assertTrue(own_files.is_link(path))
            self.assertFalse(own_files.is_link(self.dirs.data))
            found = self.listed()
        self.assertEqual((found[path].kind, found[path].what, found[path].instead),
                         (Kind.LINK, Class.LINK, Class.RECORDINGS))
        self.assertEqual(set(found), {path, str(self.dirs.data)})


@unittest.skipUnless(sys.platform == "win32", "only Windows has junctions")
class Junctions(Walk):
    def test_a_junction_is_a_link_at_every_depth(self):
        import _winapi
        elsewhere = self.tmp / "elsewhere"
        self.put(elsewhere / "status.json")
        for name in ("data/ring", "data/jobs/acme", "state/reader/jobos-acme/mine", "config"):
            with self.subTest(name):
                path = self.tmp / name
                path.parent.mkdir(parents=True, exist_ok=True)
                _winapi.CreateJunction(str(elsewhere), str(path))
                entry = self.listed()[str(path)]
                self.assertEqual((entry.kind, entry.what), (Kind.LINK, Class.LINK))
                self.assertFalse([one for one in self.listed() if "status.json" in one])
                os.rmdir(path)


class Whole(Walk):
    """A directory that another program fills is of one class with all that is in it, unless
    something lies there that is to stay."""

    WHERE = ("transcribe/acme-20260314T1015-0123", "screen-text", "reader/jobos-acme")

    def with_and_without(self, add):
        """Each of these directories with a file of the other program's own, deeper down. `add`
        puts something into it that is to stay, and returns its path where it is an entry."""
        for name in self.WHERE:
            with self.subTest(name), tempfile.TemporaryDirectory(dir=self.tmp) as alone:
                self.placed(**{one: Path(alone) / one for one in ("config", "data", "state")})
                where = self.dirs.state / name
                own = [self.put(where / "below" / "any name at all.bin"),
                       self.put(where / "task.json")]
                found = self.classes()
                for path in (*own, str(where), str(where / "below")):
                    self.assertEqual(found[path], Class.WORKING, path)
                kept = add(where)
                found = self.classes()
                for path in (*own, str(where), str(where / "below")):
                    self.assertEqual(found[path], Class.UNKNOWN, path)
                if kept:
                    self.assertNotIn(found[kept], (Class.WORKING, Class.UNKNOWN))
                # What JobOS itself keeps beside it is no matter of that.
                self.put(self.dirs.state / "server.log")
                self.assertEqual(self.classes()[str(self.dirs.state / "server.log")],
                                 Class.WORKING)

    def test_a_recording_in_it(self):
        self.with_and_without(lambda where: self.put(where / "below" / SEGMENT))

    @makes_links
    def test_a_link_in_it(self):
        self.with_and_without(lambda where: self.link(where / "below" / "x", self.tmp))

    def test_one_of_the_three_in_it(self):
        def add(where):
            self.dirs = paths.Dirs(where / "below" / "jobos", self.dirs.data, self.dirs.state)
            return self.put(self.dirs.config / "server.json")

        self.with_and_without(add)

    @makes_links
    def test_the_place_to_which_one_of_the_three_is_a_link(self):
        def add(where):
            os.symlink(where / "below", self.dirs.config)

        self.with_and_without(add)

    @makes_links
    def test_the_place_to_which_the_directory_of_the_passes_is_a_link(self):
        """In the directory itself, below it, and above it at two places."""
        for lead in (lambda where: where, lambda where: where / "below",
                     lambda where: where.parent, lambda where: self.dirs.state):
            def add(where, lead=lead):
                self.link(self.dirs.data / "passes", lead(where))

            self.with_and_without(add)

    @unittest.skipUnless(os.name == "posix" and os.getuid(), "asks the system to refuse")
    def test_a_directory_in_it_that_cannot_be_read(self):
        def add(where):
            (where / "closed").mkdir(mode=0)
            self.addCleanup(lambda: os.path.isdir(where / "closed")
                            and os.chmod(where / "closed", 0o700))

        self.with_and_without(add)

    @unittest.skipUnless(hasattr(socket, "AF_UNIX") and os.name == "posix", "makes a socket")
    def test_a_socket_that_the_other_program_left_is_of_the_same_class(self):
        where = self.dirs.state / "reader" / "jobos-acme"
        where.mkdir(parents=True)
        # By a short name, because the whole path can be too long for a socket.
        with socket.socket(socket.AF_UNIX) as left, contextlib.chdir(where):
            left.bind("s")
        entry = self.listed()[str(where / "s")]
        self.assertEqual((entry.what, entry.kind), (Class.WORKING, Kind.OTHER))

    def test_what_goes_away_while_it_is_looked_at_is_no_reason(self):
        """A server that works writes and removes files there at any moment."""
        where = self.dirs.state / "screen-text"
        path, stays = self.put(where / "001.jpg"), self.put(where / "task.json")
        looks = os.lstat

        def gone(asked, **more):
            if str(asked) == path:
                raise FileNotFoundError(2, "gone", asked)
            return looks(asked, **more)

        with mock.patch.object(os, "lstat", gone):
            self.assertEqual(self.classes()[stays], Class.WORKING)


class Placed(Walk):
    """Two of the three at one place, or one of them in another."""

    PAIRS = [(one, other) for one in ("config", "data", "state")
             for other in ("config", "data", "state") if one != other]

    def test_two_at_one_place_are_walked_once_by_both_tables(self):
        for one, other in self.PAIRS:
            with self.subTest(one=one, other=other), \
                    tempfile.TemporaryDirectory(dir=self.tmp) as alone:
                where = {name: Path(alone) / name for name in ("config", "data", "state")}
                self.placed(**{**where, one: where[other]})
                made = self.everything()
                found = self.classes()
                for path, what in made.items():
                    if os.path.basename(path) != "server.json":
                        self.assertEqual(found[path], what, path)

    def test_a_name_that_two_tables_know_at_one_place_has_the_class_that_needs_the_most(self):
        """The server's settings have the name of the note of a server that runs."""
        self.placed(config="one", state="one")
        path = self.put(self.dirs.state / "server.json")
        self.assertEqual(self.classes()[path], Class.SETTINGS)

    def test_one_in_another_has_the_table_of_its_own(self):
        for inner, outer in self.PAIRS:
            for between in ("", "mine", "jobs", "ring", "reader", "transcribe",
                            "jobs/acme/meetings"):
                with self.subTest(inner=inner, outer=outer, between=between), \
                        tempfile.TemporaryDirectory(dir=self.tmp) as alone:
                    where = {name: Path(alone) / name for name in ("config", "data", "state")}
                    self.placed(**{**where, inner: where[outer] / between / "jobos"})
                    made = self.everything()
                    found = self.listed()
                    for path, what in made.items():
                        self.assertEqual(found[path].what, what, path)
                        name = next(name for name in (inner, outer, "config", "data", "state")
                                    if Path(path).is_relative_to(getattr(self.dirs, name)))
                        self.assertEqual(found[path].top, str(getattr(self.dirs, name)))

    @makes_links
    def test_one_place_in_two_spellings_is_one_place(self):
        """The three are real directories, and a link lies above one of them."""
        (self.tmp / "disk").mkdir()
        os.symlink(self.tmp / "disk", self.tmp / "other")
        self.placed(data="disk/jobos", state="other/jobos")
        self.put(self.dirs.data / "server.db")
        self.put(self.dirs.state / "server.log")
        found = own_files.walk(self.dirs)
        self.assertEqual(sorted((os.path.basename(entry.path), entry.what) for entry in found
                                if entry.kind is Kind.FILE),
                         [("server.db", Class.RECORDS), ("server.log", Class.WORKING)])

    @makes_links
    def test_where_one_of_the_three_leads_to_another_a_name_of_both_is_the_stricter(self):
        """The settings are in the directory of the logs then, at the end of the link."""
        path = self.put(self.dirs.state / "server.json")
        log = self.put(self.dirs.state / "server.log")
        os.symlink(self.dirs.state, self.dirs.config)
        found = self.classes()
        self.assertEqual((found[path], found[log]), (Class.SETTINGS, Class.WORKING))

    @makes_links
    def test_a_directory_to_which_one_of_the_three_leads_is_on_the_list_at_its_own_place(self):
        path = self.put(self.dirs.state / "mine" / "server.json")
        os.symlink(self.dirs.state / "mine", self.dirs.config)
        self.assertEqual(self.classes()[path], Class.UNKNOWN)

    def test_one_of_the_three_among_what_the_passes_keep_has_the_table_of_its_own(self):
        """A pass's file is unknown there. A directory that goes as a whole is taken for one of the
        pass's too, because no name in it tells the two apart."""
        whole = "transcribe/acme-20260314T1015-0123/far.wav", "screen-text/001.jpg"
        for name, known in (("state", {"server.log": Class.WORKING, "notes.txt": Class.UNKNOWN,
                                       **dict.fromkeys(whole, Class.UNKNOWN)}),
                            ("config", {"server.json": Class.SETTINGS, "x.txt": Class.UNKNOWN,
                                        "client.json": Class.PAIRING})):
            for linked in (False, True) if os.name == "posix" else (False,):
                with self.subTest(name, linked=linked), \
                        tempfile.TemporaryDirectory(dir=self.tmp) as alone:
                    where = {one: Path(alone) / one for one in ("config", "data", "state")}
                    passes = where["data"] / "passes"
                    if linked:
                        self.link(passes, Path(alone) / "disk")
                        passes = Path(alone) / "disk"
                    self.placed(**{**where, name: passes / "minutes" / "jobos"})
                    notes = self.put(passes / "minutes" / "notes.txt")
                    made = {self.put(getattr(self.dirs, name) / one): what
                            for one, what in known.items()}
                    found = self.classes()
                    self.assertEqual({path: found[path] for path in made}, made)
                    self.assertEqual(found.get(notes), None if linked else Class.PASSES)


class Theirs(unittest.TestCase):
    """What the caller knows to be a person's."""

    def test_it_is_nothing_of_jobos_whatever_its_name_is_and_wherever_it_lies(self):
        with tempfile.TemporaryDirectory() as tmp:
            dirs = paths.dirs({"JOBOS_HOME": tmp})
            whole = dirs.state / "transcribe" / "acme-20260314T1015-0123"
            places = [whole / "mine", dirs.state / "server.log", dirs.data / "ring"]
            for path in (whole / "far.wav", whole / "mine" / "x", dirs.state / "server.log",
                         dirs.state / "recorder.log", dirs.data / "ring" / "status.json",
                         dirs.data / "ring" / "v-20260314T101500.mkv"):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x", encoding="utf-8")

            def known(theirs):
                return {Path(one.path).name for one in own_files.walk(dirs, theirs)
                        if one.kind is Kind.FILE and one.what is not Class.UNKNOWN}

            self.assertEqual(known([]), {"far.wav", "x", "server.log", "recorder.log",
                                         "status.json", "v-20260314T101500.mkv"})
            self.assertEqual(known([*places, Path(tmp) / "nothing"]), {"recorder.log"})
            self.assertEqual(known(places[1:2]), {"far.wav", "x", "recorder.log", "status.json",
                                                  "v-20260314T101500.mkv"})


if __name__ == "__main__":
    unittest.main()
