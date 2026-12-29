"""The certificate of a Mac, made and used by Apple's own programs.

`tests.test_macos_sign` holds the same module against stand-ins, on every system. A stand-in rests
on what somebody has seen of the real program; these tests ask the programs of the macOS that they
run on. Whatever they make is in a temporary directory: the keychain file with the certificate, and
the applications that it signs. The account's own list of keychains is read alone, and no
application is started.
"""

import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import paths
from jobos.client.recorder import macos, macos_build, macos_sign

ANOTHER = '\n@inline(never) public func anotherBuild() -> String { "another build" }\n'
"""What makes another program of the application's sources, whichever of them it is added to. The
compiler keeps a public function, also one that nobody calls."""


@unittest.skipUnless(sys.platform == "darwin", "asks Apple's own programs, which are on macOS")
class WithApplesOwnPrograms(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # JobOS's own directory on a Mac has a blank in its path too.
        self.tmp = Path(tmp.name, "with a blank")
        self.tmp.mkdir()
        home = mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "JobOS")})
        home.start()
        self.addCleanup(home.stop)
        self.dirs = paths.prepare(paths.dirs())
        self.addCleanup(macos_sign.remove, self.dirs)
        self.kept = self.keychains()

    def tearDown(self):
        self.assertEqual(self.keychains(), self.kept, "the account's own keychains are others")

    def keychains(self):
        """The account's own list of keychains and its default one, as `security` prints them."""
        return [macos_sign._run("security", name, "-d", "user").stdout
                for name in ("list-keychains", "default-keychain")]

    def identity(self):
        """The certificate, with the account's own keychains left alone and nobody asked: a program
        that has macOS ask somebody waits for the answer until its time is over."""
        began = time.monotonic()
        own = macos_sign.identity(self.dirs)
        self.assertLess(time.monotonic() - began, macos_sign.SECONDS)
        self.assertEqual(self.keychains(), self.kept)
        return own

    def small(self, own, name):
        """An application around a copy of the system's program `name`, signed with `own`."""
        app = self.tmp / f"{name}.app"
        (app / macos.PROGRAM).parent.mkdir(parents=True)
        shutil.copy(f"/usr/bin/{name}", app / macos.PROGRAM)
        (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "tech.jobos.test", "CFBundlePackageType": "APPL",
            "CFBundleExecutable": Path(macos.PROGRAM).name}))
        macos_sign._sign(own, str(app))
        return app

    def built(self, own, name, more=""):
        """The helper application, made by its own script from a copy of its sources, with `more`
        at the end of the Swift, and signed with `own`."""
        place = self.tmp / name
        place.mkdir()
        for source in macos_build.SOURCES:
            (place / source).write_bytes(macos_build.source(source).read_bytes())
        swift = next(source for source in macos_build.SOURCES if source.endswith(".swift"))
        with open(place / swift, "a", encoding="utf-8") as file:
            file.write(more)
        done = subprocess.run(["sh", str(place / "build.sh"), str(place / "out")], text=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, errors="replace",
                              stderr=subprocess.STDOUT, timeout=600, env={
                                  **os.environ, "JOBOS_SIGN_IDENTITY": own.sha1,
                                  "JOBOS_SIGN_KEYCHAIN": str(own.keychain),
                                  "JOBOS_SIGN_HOME": str(own.home)})
        self.assertEqual(done.returncode, 0, done.stdout)
        return place / "out" / macos.BUNDLE

    def assert_one_to_macos(self, own, one, other):
        """Two builds that differ, which macOS cannot tell apart by what it goes by."""
        code = [re.search("^CDHash=(.+)$", macos_sign._run("codesign", "-d", "-vvv", str(app))
                          .stderr, re.M)[1] for app in (one, other)]
        self.assertNotEqual(*code, "these are not two builds")
        self.assertRegex(macos_sign.requirement(one), "^designated => identifier ")
        self.assertEqual(macos_sign.requirement(one), macos_sign.requirement(other))
        self.assertTrue(own.has_signed(one) and own.has_signed(other))

    def test_two_applications_that_it_has_signed_are_one_to_macos(self):
        own = self.identity()
        self.assertRegex(own.sha1, r"\A[0-9A-F]{40}\Z")
        self.assert_one_to_macos(own, self.small(own, "true"), self.small(own, "false"))

    def test_two_builds_of_the_helper_application_are_one_to_macos(self):
        if not macos_build._has_tools():
            self.skipTest("Apple's command line tools are not installed on this Mac")
        own = self.identity()
        self.assert_one_to_macos(own, self.built(own, "one"), self.built(own, "other", ANOTHER))

    def test_a_making_takes_a_small_part_of_the_room_that_is_looked_for(self):
        run, taken = macos_sign._run, []

        def weighs(*words, **options):
            done = run(*words, **options)
            taken.append(sum(path.stat().st_size for path in
                             (self.dirs.config / macos_sign.DIRECTORY).rglob("*")))
            return done

        with mock.patch.object(macos_sign, "_run", weighs):
            self.identity()
        self.assertLess(4 * max(taken), macos_sign.ROOM)

    def test_the_file_is_opened_again_after_macos_has_locked_it(self):
        """Also for one that a JobOS from before has made, without a home for `codesign`."""
        own = self.identity()
        macos_sign._ask("security", "lock-keychain", str(own.keychain))
        shutil.rmtree(own.home)
        self.assertEqual(self.identity(), own)
        self.assertTrue(own.has_signed(self.small(own, "true")))

    def test_one_that_cannot_be_used_any_more_is_replaced(self):
        own = self.identity()
        password = own.keychain.with_name(macos_sign.PASSWORD)
        for what, spoil in (("a wrong password", lambda: password.write_text("0" * 48)),
                            ("no password", password.unlink),
                            ("no file", own.keychain.unlink),
                            ("a damaged file", lambda: own.keychain.write_bytes(b"no keychain"))):
            with self.subTest(what):
                macos_sign._ask("security", "lock-keychain", str(own.keychain))
                spoil()
                another = self.identity()
                self.assertNotEqual(another.sha1, own.sha1)
                self.assertEqual(self.identity(), another)
                own = another

    def test_nothing_is_left_of_it_and_the_application_stays_as_it_was(self):
        own = self.identity()
        app = self.small(own, "true")
        signed = macos_sign.requirement(app)
        self.assertEqual(macos_sign.remove(self.dirs), [])
        self.assertFalse(own.keychain.parent.exists())
        self.assertEqual(self.keychains(), self.kept)
        self.assertEqual(macos_sign.requirement(app), signed)
        macos_sign._ask("codesign", "--verify", "--strict", str(app))


if __name__ == "__main__":
    unittest.main()
