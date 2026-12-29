"""The certificate that JobOS makes on a Mac, once, and signs the helper application with.

`security`, `openssl` and `codesign` are the stand-ins of `tests.test_macos_permissions`. They keep
what the real ones keep: a keychain file with its password and its certificates, whether the file is
open, and the account's list of keychains. Whatever would bring up a question on the person's screen
is written down there, and no test here may find one.
"""

import contextlib
import errno
import json
import os
import re
import shutil
import stat
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.client.recorder import macos_sign
from tests.test_macos_permissions import OnAMac, on_a_stand_in_mac

KEYCHAIN_OF_A_MAC = 25_788
"""The bytes of the keychain file with the certificate on macOS 27.2. The stand-in's is smaller."""


class Killed(BaseException):
    """What the end of the program from outside is here."""


def on_both_kinds_of_mac(case):
    """Have the tests of `case` run on a stand-in Mac with the `codesign` of macOS 15 and 26, which
    finds a certificate only by the list of keychains of its home directory, and once more, as a
    class with `On27` behind its name, on one with that of macOS 27."""
    newer = type(f"{case.__name__}On27", (case,),
                 {"NEWER": True, "__doc__": case.__doc__, "__module__": case.__module__})
    globals()[newer.__name__] = on_a_stand_in_mac(newer)
    return on_a_stand_in_mac(case)


class Signing(OnAMac):
    """An account on a Mac for which no certificate was made yet."""

    NEWER = False

    def setUp(self):
        super().setUp()
        self.mac.change(newer=self.NEWER)
        self.person_has(self.mac.kept["listed"], self.mac.kept["default"])
        self.dirs = paths.prepare(paths.dirs())
        self.place = self.dirs.config / "signing"
        self.keychain = self.place / "jobos-signing.keychain-db"
        self.password = self.place / "password"

    def person_has(self, listed, default):
        """The account's own list of keychains and its default one. No test may leave others."""
        self.of_the_person = listed, default
        self.mac.change(listed=listed, default=default)

    def of_the_account(self):
        return self.mac.kept["listed"], self.mac.kept["default"]

    def tearDown(self):
        kept = self.mac.kept
        self.assertEqual(kept["asked"], [], "macOS asked the person for a password")
        self.assertEqual(self.of_the_account(), self.of_the_person,
                         "the account's own list of keychains or its default one is another")
        if not kept["adopts"]:
            self.assertEqual(kept["set"], 0, "one of the two was set for a moment")

    def identity(self):
        return macos_sign.identity(self.dirs)

    def refused(self):
        """Why there is no certificate. Nothing is left at its place then."""
        with self.assertRaises(macos_sign.Unusable) as why:
            self.identity()
        self.assertFalse(self.place.exists(), "something of it is left")
        return str(why.exception)

    def made(self):
        return self.mac.kept["made"]

    @contextlib.contextmanager
    def without(self, name):
        """A Mac on which the program `name` cannot be started."""
        program, away = self.mac.bin / name, self.tmp / "away"
        program.rename(away)
        try:
            yield
        finally:
            away.rename(program)

    @contextlib.contextmanager
    def disk_with(self, free, but=None):
        """A disk that takes no file of more than `free` bytes, and not the file `but`. It is full
        for what the module writes itself: the stand-ins have a disk of their own."""
        text, atomic = Path.write_text, files.write_atomic

        def refuses(path, data):
            if len(data) > free or path == but:
                raise OSError(errno.ENOSPC, "No space left on device")

        def write_text(path, data, **options):
            refuses(path, data)
            return text(path, data, **options)

        def write_atomic(path, data, private=False):
            refuses(path, data)
            atomic(path, data, private)

        with mock.patch.object(Path, "write_text", write_text), \
                mock.patch.object(files, "write_atomic", write_atomic):
            yield

    def application(self, name="JobOS.app", signed=None):
        """An application, signed with the certificate `signed` or else ad hoc."""
        app = self.home / name
        self.mac.install(app)
        if signed:
            macos_sign._sign(signed, str(app))
        else:
            macos_sign._ask("codesign", "--force", "-s", "-", str(app))
        return app


@on_both_kinds_of_mac
class TheCertificate(Signing):
    def test_it_is_made_once_and_is_the_same_from_then_on(self):
        first = self.identity()
        self.assertRegex(first.sha1, r"\A[0-9A-F]{40}\Z")
        self.assertEqual(first.keychain, self.keychain)
        self.assertEqual((self.identity(), self.made()), (first, 1))

    def test_it_lies_in_a_directory_that_this_account_alone_can_open(self):
        umask = os.umask(0o022)
        try:
            self.identity()
        finally:
            os.umask(umask)
        self.assertEqual({path.name: stat.S_IMODE(path.stat().st_mode)
                          for path in (self.place, *self.place.iterdir())},
                         {"signing": 0o700, "jobos-signing.keychain-db": 0o600, "password": 0o600,
                          "home": 0o700},
                         "and nothing else, such as the key as it was made, is left there")

    def test_the_password_stands_in_no_command_line(self):
        self.identity()
        self.identity()
        word, kept = self.password.read_text(encoding="utf-8"), self.mac.kept
        self.assertRegex(word, r"\A[0-9a-f]{48}\Z")
        self.assertEqual([call for call in kept["calls"] if word in " ".join(call)], [])
        self.assertGreater(sum(word in line for line in kept["told"]), 3)
        shutil.rmtree(self.place)
        self.identity()
        self.assertNotEqual(self.password.read_text(encoding="utf-8"), word)

    def test_it_is_for_the_signing_of_code_and_lasts(self):
        """Another certificate would have macOS ask the person anew, so it does not run out."""
        self.identity()
        held = json.loads(self.keychain.read_text(encoding="utf-8"))
        [certificate] = held["identities"]
        self.assertEqual((certificate["name"], certificate["for"], certificate["days"]),
                         ("JobOS on this Mac", "critical, codeSigning", 7300))
        self.assertIs(held["locks itself"], False, "the file stays open for as long as a login")

    def test_a_keychain_that_macos_locks_once_it_is_made_is_opened_first(self):
        self.mac.change(shuts=True)
        self.assertEqual(self.identity(), self.identity())

    def test_it_is_macos_own_openssl_that_makes_it(self):
        """Another one, which can stand first on the `PATH`, can write the key in a form that
        `security` does not read."""
        self.assertEqual(self.openssl_of_macos, "/usr/bin/openssl")

    def test_no_program_can_ask_in_the_terminal_and_none_is_waited_for_for_ever(self):
        self.identity()
        self.assertNotIn(os.getsid(0), self.mac.kept["sessions"])
        run, given = macos_sign.subprocess.run, []

        def noted(words, **options):
            given.append((options["timeout"], options["input"] is None))
            return run(words, **options)

        with mock.patch.object(macos_sign.subprocess, "run", noted):
            self.identity()
        self.assertEqual(set(given), {(macos_sign.SECONDS, False)})

    def test_two_applications_that_differ_are_one_to_macos(self):
        own = self.identity()
        one, other = (self.application(name, signed=own) for name in ("one.app", "other.app"))
        with open(other / "Contents" / "MacOS" / "JobOS", "a", encoding="utf-8") as program:
            program.write("# another build\n")
        self.assertEqual(macos_sign.requirement(one), macos_sign.requirement(other))
        self.assertIn(own.sha1.lower(), macos_sign.requirement(one))


@on_both_kinds_of_mac
class ALaterBuild(Signing):
    """The certificate is there, and macOS has locked its file, as after every login."""

    def setUp(self):
        super().setUp()
        self.first = self.identity()
        self.mac.change(open=[], calls=[], told=[])

    def assert_made_anew(self):
        second = self.identity()
        self.assertNotEqual(second.sha1, self.first.sha1)
        self.assertEqual((second.keychain, self.made()), (self.keychain, 2))
        self.assertEqual(self.identity(), second)
        self.assertEqual(sorted(path.name for path in self.place.iterdir()),
                         ["home", "jobos-signing.keychain-db", "password"])

    def test_the_file_is_opened_before_anything_is_wanted_of_it(self):
        self.assertEqual(self.identity(), self.first)
        self.assertEqual(self.mac.kept["open"], [str(self.keychain)])

    def test_one_that_its_password_does_not_open_is_replaced(self):
        self.password.write_text("0" * 48, encoding="utf-8")
        self.assert_made_anew()

    def test_one_whose_password_is_gone_is_replaced(self):
        for left in (None, "", "\n", 'x" "y'):
            with self.subTest(left):
                self.mac.change(open=[], made=1)
                self.password.unlink()
                if left is not None:
                    self.password.write_text(left, encoding="utf-8")
                self.first = macos_sign.Identity("none", self.keychain)
                self.assert_made_anew()
                self.assertNotIn('"x"', "".join(self.mac.kept["told"]))

    def test_a_password_that_an_editor_has_ended_with_a_new_line_opens_it(self):
        with open(self.password, "a", encoding="utf-8") as file:
            file.write("\n")
        self.assertEqual(self.identity(), self.first)

    def test_one_whose_file_is_gone_is_replaced(self):
        self.keychain.unlink()
        self.assert_made_anew()

    def test_one_whose_file_is_damaged_is_replaced(self):
        self.keychain.write_bytes(b"\x00 no keychain")
        self.assert_made_anew()

    def test_a_file_without_a_certificate_is_replaced(self):
        held = json.loads(self.keychain.read_text(encoding="utf-8"))
        self.keychain.write_text(json.dumps({**held, "identities": []}), encoding="utf-8")
        self.assert_made_anew()

    def test_one_with_which_nothing_can_be_signed_is_replaced(self):
        """A trial says so before the build, which has a recorder ended and no limit of time."""
        self.mac.change(refuses=[self.first.sha1])
        self.assert_made_anew()

    def test_nothing_that_could_ask_comes_after_an_unlocking_that_failed(self):
        """Neither its status nor its complaint is needed for that where the other one is there."""
        self.password.write_text("0" * 48, encoding="utf-8")
        for mild in (False, True):
            self.mac.change(open=[], mild=mild)
            with self.subTest(mild=mild), \
                    self.assertRaisesRegex(macos_sign.Unusable, "passphrase you entered is not"):
                macos_sign._opened(self.place)
        self.mac.change(fails=["security -i"])
        with self.assertRaisesRegex(macos_sign.Unusable, "ended with status 1"):
            macos_sign._opened(self.place)

    def test_a_making_that_was_broken_off_is_begun_anew(self):
        run = macos_sign._run
        for command in ("create-keychain", "import", "set-key-partition-list", "find-identity"):
            with self.subTest(before=command):
                shutil.rmtree(self.place)
                self.mac.change(open=[], made=1)

                def ends(*words, told="", **options):
                    if command in words or told.startswith(command):
                        raise Killed
                    return run(*words, told=told, **options)

                with mock.patch.object(macos_sign, "_run", ends), self.assertRaises(Killed):
                    self.identity()
                self.mac.change(open=[])
                self.identity()
                self.assertEqual(self.mac.kept["asked"], [])
                self.assertEqual(sorted(path.name for path in self.place.iterdir()),
                                 ["home", "jobos-signing.keychain-db", "password"])
                # Once the password stands there, the certificate is whole.
                self.assertEqual(self.made(), 2 if command == "find-identity" else 3)


@on_both_kinds_of_mac
class TheListOfKeychains(Signing):
    """The account's own list of keychains and its default one are the person's."""

    def setUp(self):
        super().setUp()
        self.mac.change(adopts=True)

    def test_they_are_the_same_afterward_as_before(self):
        login = str(self.tmp / "Library" / "Keychains" / "login.keychain-db")
        other = str(self.tmp / "a second one" / "work.keychain-db")
        for listed, default in (([login], [login]), ([other, login], [login]), ([login], []),
                                ([], [])):
            with self.subTest(listed=listed, default=default):
                self.person_has(listed, default)
                own = self.identity()
                self.assertEqual(self.of_the_account(), (listed, default))
                self.identity()
                self.assertEqual(self.of_the_account(), (listed, default))
                self.assertTrue(own.keychain.exists())
                shutil.rmtree(self.place)

    def test_they_are_the_same_at_every_moment_where_macos_leaves_them_alone(self):
        """A JobOS that is ended halfway, whenever that is, leaves nothing of its own in them."""
        self.mac.change(adopts=False)
        run, seen = macos_sign._run, []

        def looks(*words, **options):
            done = run(*words, **options)
            seen.append(self.of_the_account())
            return done

        with mock.patch.object(macos_sign, "_run", looks):
            self.application(signed=self.identity())
            self.identity()
            macos_sign.remove(self.dirs)
        self.assertGreater(len(seen), 15)
        self.assertEqual([one for one in seen if one != self.of_the_person], [])
        self.assertEqual(self.mac.kept["set"], 0)

    def test_where_a_program_does_not_end_they_are_the_same_too(self):
        """Also where macOS has put the new file there by then."""
        for name in ("security create-keychain", "security import", "security list-keychains",
                     "codesign"):
            with self.subTest(name), self.mac.standing(name):
                self.assertIn("did not end within", self.refused())
            self.assertEqual(self.of_the_account(), self.of_the_person)

    def test_where_macos_does_not_take_the_file_out_again_it_is_given_up(self):
        kept = self.of_the_account()
        self.mac.change(clings=True)
        self.assertIn("list of keychains", self.refused())
        self.assertEqual(self.of_the_account(), kept)

    def test_a_list_that_cannot_be_written_back_word_for_word_is_not_written(self):
        """`security` prints a path that is not plain in another form, and a list that was set to
        what was understood of it would lack a keychain of the person's."""
        listed = [str(self.tmp / 'a "login".keychain-db')]
        self.person_has(listed, self.mac.kept["default"])
        self.assertIn("list of keychains", self.refused())
        self.assertEqual(self.mac.kept["listed"], listed)
        self.assertEqual(self.mac.kept["set"], 0)

    def test_a_list_that_cannot_be_read_is_not_put_at_risk(self):
        self.mac.change(fails=["security list-keychains"])
        self.assertIn("the stand-in for list-keychains fails", self.refused())
        self.assertEqual(self.made(), 0)

    def test_a_making_that_ends_in_its_middle_leaves_them_right_too(self):
        kept = self.of_the_account()
        for ends in (Killed, macos_sign.Unusable("no")):
            with self.subTest(ends), mock.patch.object(
                    macos_sign, "_tell", side_effect=self.told_and(ends, "import")), \
                    self.assertRaises((Killed, macos_sign.Unusable)):
                self.identity()
            self.assertEqual(self.of_the_account(), kept)

    def told_and(self, ends, command):
        tell = macos_sign._tell

        def told(word, line, *paths_):
            if line.startswith(command):
                raise ends
            tell(word, line, *paths_)
        return told


@on_both_kinds_of_mac
class TheHomeOfCodesign(Signing):
    """`codesign` runs in a home directory of its own, whose list of keychains has the one file. So
    it finds the certificate on every macOS, and the account's own list has nothing of it."""

    def setUp(self):
        super().setUp()
        self.first = self.identity()

    def assert_finds_it(self, own):
        self.assertEqual((own.sha1, self.made()), (self.first.sha1, 1))
        self.assertEqual(macos_sign._ask("security", "list-keychains", "-d", "user",
                                         home=own.home).splitlines(), [f'    "{own.keychain}"'])
        self.assertTrue(own.has_signed(self.application(signed=own)))

    def test_it_is_beside_the_file_and_its_list_has_that_file_alone(self):
        self.assertEqual(self.first.home, self.place / "home")
        self.assert_finds_it(self.first)

    def test_one_that_is_gone_or_has_another_list_is_put_right(self):
        """A JobOS from before made the certificate without one."""
        [file] = [path for path in self.first.home.rglob("*") if path.is_file()]
        for number, spoils in enumerate((lambda: shutil.rmtree(self.first.home),
                                         lambda: shutil.rmtree(file.parent), file.unlink,
                                         lambda: file.write_text('{"listed": ["another"]}'))):
            with self.subTest(number=number):
                spoils()
                self.assert_finds_it(self.identity())

    def test_its_list_follows_a_directory_that_was_moved(self):
        (self.tmp / "jobos").rename(self.tmp / "moved")
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "moved")}):
            own = macos_sign.identity(paths.dirs())
        self.assertEqual(own.keychain, self.tmp / "moved" / self.keychain.relative_to(
            self.tmp / "jobos"))
        self.assert_finds_it(own)

    def test_a_path_that_leads_through_a_link_is_the_same_file(self):
        """`security` prints where a path leads. On a Mac the temporary files are behind a link."""
        (self.tmp / "link").symlink_to(self.tmp / "jobos")
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / "link")}):
            own = macos_sign.identity(paths.dirs())
        self.assertEqual((own.sha1, self.made()), (self.first.sha1, 1))
        self.assertIn(str(self.tmp / "link"), str(own.keychain))

    def test_a_path_that_security_prints_in_another_form_is_taken_for_the_file(self):
        """One with an umlaut stands there in figures."""
        run = macos_sign._run

        def in_figures(*words, **options):
            done = run(*words, **options)
            if "list-keychains" in words and options.get("home") and "-s" not in words:
                done.stdout = "    0x2F55C3BC  \"/U\\303\\274\"\n"
            return done

        with mock.patch.object(macos_sign, "_run", in_figures):
            self.assertEqual(self.identity(), self.first)


@on_both_kinds_of_mac
class Keeping(Signing):
    """A certificate that works is there. A new one would have macOS ask the person again, so it is
    not given up where nothing can be written at this moment, or where a program says nothing."""

    def setUp(self):
        super().setUp()
        self.first = self.identity()
        self.mac.change(open=[], calls=[])

    def kept(self):
        """Why the certificate cannot be used now. It is there as it was, and nothing beside it."""
        before = self.held()
        with self.assertRaises(macos_sign.Unusable) as why:
            self.identity()
        self.assertEqual(self.held(), before)
        self.assertEqual(list(self.dirs.config.iterdir()), [self.place])
        self.assertNotIn("delete-keychain", sum(self.mac.calls("security"), []))
        return str(why.exception)

    def held(self):
        return {path: path.read_bytes() for path in self.place.rglob("*") if path.is_file()}

    def assert_works_again(self):
        self.assertEqual((self.identity(), self.made()), (self.first, 1))

    def test_a_disk_that_is_full_at_the_trial_file(self):
        with self.disk_with(0):
            self.assertEqual(self.kept(), "No space left on device")
        self.assert_works_again()

    def test_a_disk_that_is_full_at_codesign_alone(self):
        """The trial file has room and the signature has none. A disk that would still take the
        keychain file of a Mac twice has too little as well: a making writes other files too."""
        self.mac.change(fails=["codesign"])
        for free in (100, 2 * KEYCHAIN_OF_A_MAC):
            with self.subTest(free=free), self.disk_with(free):
                self.assertEqual(self.kept(), "No space left on device")
        self.mac.change(fails=[])
        self.assert_works_again()

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0,
                     "an administrator writes into every directory")
    def test_a_directory_that_takes_no_change(self):
        """The one of the certificate, and the one that it is in."""
        for directory, fails in ((self.place, []), (self.place.parent, ["codesign"])):
            with self.subTest(directory.name):
                self.mac.change(fails=fails)
                directory.chmod(0o500)
                try:
                    self.assertRegex(self.kept(),
                                     f"^{re.escape(str(directory))}/.+: Permission denied$")
                finally:
                    directory.chmod(0o700)
                self.mac.change(fails=[])
                self.assert_works_again()

    def test_a_program_that_cannot_be_started_says_nothing_of_it(self):
        for name in ("security", "codesign"):
            with self.subTest(name):
                with self.without(name):
                    self.assertRegex(self.kept(), f"^`{name}` could not be started: .+")
                self.assert_works_again()

    def test_a_program_that_stands_still_says_nothing_of_it(self):
        for name in ("security", "codesign"):
            with self.subTest(name):
                with self.mac.standing(name):
                    self.assertEqual(
                        self.kept(), f"`{name}` did not end within {macos_sign.SECONDS} seconds")
                self.assert_works_again()

    def test_a_home_for_codesign_that_cannot_be_made_says_nothing_of_it(self):
        self.mac.change(fails=["security list-keychains"])
        self.assertEqual(self.kept(), "`security` said: the stand-in for list-keychains fails")
        self.mac.change(fails=[])
        self.assert_works_again()
        shutil.rmtree(self.first.home)
        self.first.home.write_text("a file is in the way", encoding="utf-8")
        self.assertEqual(self.kept(), f"{self.first.home} cannot be used: File exists")
        self.first.home.unlink()
        self.assert_works_again()

    def test_a_list_that_security_did_not_write_says_nothing_of_it(self):
        """`security` ends well then. No list is there, or that from before the directory moved."""
        [file] = [path for path in self.first.home.rglob("*") if path.is_file()]
        for left in ('{"listed": [], "default": []}',
                     json.dumps({"listed": [str(self.tmp / "before" / self.keychain.name)]})):
            with self.subTest(left):
                file.write_text(left, encoding="utf-8")
                self.mac.change(mute=True)
                self.assertEqual(self.kept(), "`security` wrote no list of keychains for "
                                              f"`codesign` in {self.first.home}")
                self.mac.change(mute=False)
                self.assert_works_again()

    def test_with_room_one_that_signs_nothing_is_replaced(self):
        self.mac.change(refuses=[self.first.sha1])
        with self.disk_with(macos_sign.ROOM):
            self.assertNotEqual(self.identity().sha1, self.first.sha1)
        self.assertEqual(self.made(), 2)
        self.assertEqual(list(self.dirs.config.iterdir()), [self.place])

    def test_the_first_one_of_a_mac_needs_no_more_room_than_it_takes(self):
        """Nothing is deleted for it."""
        shutil.rmtree(self.place)
        with self.disk_with(2 * KEYCHAIN_OF_A_MAC):
            self.identity()
        self.assertEqual(self.made(), 2)


@on_both_kinds_of_mac
class WhereNoneCanBeMade(Signing):
    def test_the_reason_is_what_the_program_said(self):
        for fails, said in (("openssl", "the stand-in for openssl fails"),
                            ("security", "the stand-in for security fails"),
                            ("codesign", "the stand-in for codesign fails"),
                            ("security create-keychain", "the stand-in for create-keychain fails"),
                            ("security set-keychain-settings", "set-keychain-settings fails"),
                            ("security import", "the stand-in for import fails"),
                            ("security set-key-partition-list", "set-key-partition-list fails"),
                            ("security find-identity", "the stand-in for find-identity fails")):
            with self.subTest(fails):
                self.mac.change(fails=[fails])
                why = self.refused()
                self.assertIn(said, why)
                self.assertNotIn("\n", why)
                self.assertFalse(why.endswith("."), "it is a part of a sentence")

    def test_a_program_that_is_not_there_is_named(self):
        for name in ("security", "codesign", "openssl"):
            with self.subTest(name), self.without(name):
                self.assertRegex(self.refused(), f"`{name}` could not be started: .+")

    def test_a_program_that_stands_still_is_ended(self):
        for name in ("security", "codesign", "openssl"):
            with self.subTest(name), self.mac.standing(name), \
                    self.assertRaises(macos_sign.Unusable) as why:
                self.identity()
            self.assertEqual(str(why.exception),
                             f"`{name}` did not end within {macos_sign.SECONDS} seconds")

    def test_the_password_is_in_no_reason(self):
        """`security` can say again what it was told."""
        words = mock.patch.object(macos_sign.secrets, "token_hex", return_value="ab" * 24)
        with words, mock.patch.object(macos_sign, "_run", side_effect=self.repeats()):
            why = self.refused()
        self.assertIn("no such command", why)
        self.assertNotIn("abab", why)

    def repeats(self):
        run = macos_sign._run

        def runs(*words, told="", **options):
            done = run(*words, told=told, **options)
            if told:
                done.stderr = f"security: no such command: {told}"
            return done
        return runs

    def test_a_full_disk_is_a_reason_and_no_error_of_the_build(self):
        """At the first file of a making, and at the last one."""
        for free, but in ((0, None), (macos_sign.ROOM, self.password)):
            with self.subTest(free=free), self.disk_with(free, but):
                self.assertEqual(self.refused(), "No space left on device")
        self.assertEqual(self.made(), 1)

    def test_what_is_in_the_way_of_the_directory_is_named_with_what_it_is(self):
        self.place.write_text("a file is in the way", encoding="utf-8")
        with self.assertRaises(macos_sign.Unusable) as why:
            self.identity()
        self.assertEqual(str(why.exception), f"{self.place} cannot be used: Not a directory")
        self.assertEqual(self.made(), 0)

    def test_a_directory_that_cannot_be_deleted_is_used_again(self):
        self.identity()
        self.password.unlink()
        rmtree = shutil.rmtree

        def stays(path, *more, **options):
            if path == self.place:
                raise PermissionError(1, "Not permitted", str(path))
            rmtree(path, *more, **options)

        with mock.patch.object(macos_sign.shutil, "rmtree", stays):
            self.assertEqual(self.identity().keychain, self.keychain)
        self.assertEqual(self.made(), 2)

    def test_a_path_that_security_cannot_be_told_is_not_told(self):
        for name in ('a "place"', "a\\place", "a\nplace"):
            with self.subTest(name), \
                    mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.tmp / name)}):
                self.dirs = paths.prepare(paths.dirs())
                self.place = self.dirs.config / "signing"
                self.assertIn("cannot be told", self.refused())
                self.assertEqual(self.mac.kept["told"], [])


@on_both_kinds_of_mac
class WhoHasSigned(Signing):
    """A build now keeps what macOS allows an application that this certificate has signed."""

    def test_an_application_that_it_has_signed(self):
        own = self.identity()
        self.assertIs(own.has_signed(self.application(signed=own)), True)

    def test_every_other_application(self):
        own = self.identity()
        self.assertIs(own.has_signed(self.application()), False)
        self.assertIs(own.has_signed(self.home / "nothing.app"), False)
        by_it = self.application(signed=own)
        self.keychain.unlink()
        self.assertIs(self.identity().has_signed(by_it), False, "one of the certificate before")

    def test_what_macos_goes_by_is_empty_where_it_cannot_be_read(self):
        app = self.application()
        self.assertRegex(macos_sign.requirement(app), r'cdhash H"[0-9a-f]{40}"\Z')
        self.mac.change(stands=["codesign"])
        with mock.patch.object(macos_sign, "SECONDS", 1):
            self.assertEqual(macos_sign.requirement(app), "")


@on_both_kinds_of_mac
class Removing(Signing):
    def test_the_key_its_file_and_the_directory_are_gone_and_the_application_stays(self):
        own = self.identity()
        app = self.application(signed=own)
        kept = self.mac.kept
        self.mac.change(listed=[str(self.keychain), *kept["listed"]])
        before = macos_sign.requirement(app)
        self.assertEqual(macos_sign.remove(self.dirs), [])
        self.assertFalse(self.place.exists())
        self.assertEqual(self.mac.kept["listed"], kept["listed"], "a person had put it there")
        self.assertEqual(macos_sign.requirement(app), before)

    def test_where_there_is_none_nothing_is_started(self):
        self.assertEqual(macos_sign.remove(self.dirs), [])
        self.assertEqual(self.mac.kept["calls"], [])

    def test_what_is_gone_all_the_same_was_not_refused(self):
        self.identity()
        self.mac.change(fails=["security delete-keychain"])
        self.assertEqual(macos_sign.remove(self.dirs), [])
        self.assertFalse(self.place.exists())

    def test_what_was_refused_is_returned(self):
        self.identity()
        self.mac.change(fails=["security delete-keychain"])
        with mock.patch.object(macos_sign.shutil, "rmtree",
                               side_effect=PermissionError(1, "Not permitted", str(self.place))):
            refused = macos_sign.remove(self.dirs)
        self.assertEqual(refused, ["`security` said: the stand-in for delete-keychain fails",
                                   f"{self.place} cannot be used: Not permitted"])
        self.assertTrue(self.keychain.exists())


@on_both_kinds_of_mac
class TheReadme(Signing):
    """The README of the helper application tells a person how to be rid of the certificate."""

    def test_its_lines_remove_what_was_made(self):
        text = (Path(__file__).parents[1] / "helpers/macos/README.md").read_text(encoding="utf-8")
        [lines] = re.findall(r"^```\n(signing=.+?)^```$", text, re.M | re.S)
        self.place = paths.dirs({}, "darwin", self.home).config / "signing"
        self.dirs = paths.dirs({"JOBOS_HOME": str(self.place.parents[1])})
        own = self.identity()
        self.assertEqual(own.keychain.parent, self.place)
        done = subprocess.run(["sh", "-e"], input=lines, env={**os.environ, "HOME": str(self.home)},
                              capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn(["security", "delete-keychain", str(own.keychain)], self.mac.kept["calls"])
        self.assertFalse(self.place.exists())


class OnEverySystem(unittest.TestCase):
    def test_the_words_for_openssl_are_whole(self):
        """`openssl` takes a section that is missing for one that is empty."""
        for name in ("dn", "ext"):
            self.assertIn(f"\n[{name}]\n", macos_sign.REQUEST)
        self.assertTrue(re.search(r"^basicConstraints = critical, CA:false$",
                                  macos_sign.REQUEST, re.M))


if __name__ == "__main__":
    unittest.main()
