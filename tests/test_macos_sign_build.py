"""The helper application is signed with the certificate of the Mac, and an update asks nobody.

The Mac is the stand-in of `tests.test_macos_permissions`: it goes by the certificate of an
application that is signed with one, and it writes down every question that would come up on the
person's screen, those about the application and those for the password of a keychain.
"""

import contextlib
import errno
import io
import json
import os
import shutil
import subprocess
import unittest
from unittest import mock

from jobos import paths, setup, update
from jobos.client.recorder import macos, macos_build, macos_sign, needs
from tests import forked
from tests.test_care_update_finish import GOES_ON
from tests.test_care_update_macos import ALLOWED, NOTHING, STAYS
from tests.test_care_update_macos import OnAMac as AnUpdate
from tests.test_macos_permissions import APPLICATION, Building, CtrlC, on_a_stand_in_mac
from tests.test_recorder_macos_build import Person

BOTH_ASKED = [[APPLICATION, "microphone"], [APPLICATION, "screen"]]

FORGOTTEN = ("It is a different build from the one that was there, so macOS was told to forget "
             "what it allowed that one.\n")
KEPT = ("It is signed with the same certificate as the one that was there, so what macOS allows it "
        "stays.\n")
NAMED = "`jobos client allow` has macOS ask whether it may use the screen and the microphone.\n"

NONE_HERE = ("jobos: the application gets a signature that stands for this one build, because "
             "JobOS has no certificate for it on this Mac ({}), so macOS asks again whether JobOS "
             "may record after every update that changes the application.\n")

NOT_NOW = ("jobos: the helper application was not built again, because the certificate with which "
           "JobOS signs it cannot be used at this moment ({}). Without it macOS would ask again "
           "whether JobOS may record. The application at {} is as it was. If this stays so, delete "
           "the directory {}: the next build then makes another certificate, and macOS asks once "
           "more.\n")

LAST_TIME = (" This is the last time that an update asks this of you: JobOS signs the application "
             "with a certificate that it has made on this Mac, and from now on macOS goes by the "
             "certificate and not by the one build.\n")


def signing(dirs):
    return dirs.config / "signing"


class Signed(Building):
    """An application that an older JobOS has built and signed ad hoc, and that the person has
    allowed everything. Nobody has said how a build is to be signed."""

    def setUp(self):
        super().setUp()
        self.client("allow")
        self.forget()

    def forget(self):
        self.mac.change(asked=[], calls=[])

    def builds(self, name, **environment):
        """Build the application anew, from other sources. Returns what was printed."""
        code, out, err = self.build(build=name, **environment)
        self.assertEqual((code, err), (0, ""))
        return out

    def signature(self):
        """What the script has told `codesign` of the signature of the application."""
        [words] = [words for words in self.mac.calls("codesign") if "--entitlements" in words]
        return words[words.index("--entitlements") + 2:-1]

    def asked(self):
        """What came up on the person's screen since it was last looked at."""
        asked = self.mac.kept["asked"]
        self.forget()
        return asked

    def certificate(self):
        return macos_sign.identity(paths.dirs())


@on_a_stand_in_mac
class ABuild(Signed):
    def test_it_is_signed_with_the_certificate_in_its_own_keychain_file(self):
        """By the `codesign` of macOS 26, which has to find that file in a list, and of macOS 27."""
        lists = self.mac.kept["listed"], self.mac.kept["default"]
        for newer in (False, True):
            with self.subTest(newer=newer):
                self.mac.change(newer=newer, calls=[])
                self.builds(f"the second build, {newer}")
                words = self.signature()
                own = self.certificate()
                self.assertEqual(words, ["--keychain", str(own.keychain), "-s", own.sha1])
                self.assertTrue(own.has_signed(self.app))
        kept = self.mac.kept
        self.assertEqual(((kept["listed"], kept["default"]), kept["set"]), (lists, 0))

    def test_the_change_to_the_certificate_has_macos_ask_once_and_no_later_build_does(self):
        out = self.builds("the second build")
        self.assertIn(f"\n{FORGOTTEN}macOS asks about the application JobOS now", out)
        self.assertEqual(self.asked(), BOTH_ASKED)
        for name in ("the third build", "the fourth build"):
            with self.subTest(name):
                self.assertTrue(self.builds(name).endswith(f"\n{KEPT}"))
                self.assertIn(name, self.program.read_text(encoding="utf-8"))
                self.assertEqual(self.mac.calls("tccutil"), [])
                self.assertEqual(self.asked(), [])

    def test_after_a_login_which_locks_the_keychain_nobody_is_asked_for_its_password(self):
        self.builds("the second build")
        self.forget()
        self.mac.change(open=[])
        self.assertTrue(self.builds("the third build").endswith(f"\n{KEPT}"))
        self.assertEqual(self.asked(), [])

    def test_where_the_certificate_is_lost_a_new_one_costs_one_more_round(self):
        self.builds("the second build")
        self.forget()
        for lost in (lambda: (signing(paths.dirs()) / "password").write_text("0" * 48),
                     (signing(paths.dirs()) / macos_sign.KEYCHAIN).unlink):
            lost()
            self.mac.change(open=[])
            self.assertIn(FORGOTTEN, self.builds("the next build"))
            self.assertEqual(self.asked(), BOTH_ASKED)
            self.assertTrue(self.builds("the one after it").endswith(f"\n{KEPT}"))
            self.assertEqual(self.asked(), [])

    def test_an_application_with_the_same_certificate_that_macos_does_not_let_record(self):
        """It says so itself, as it does for a build that changes nothing."""
        self.builds("the second build")
        self.mac.change(asked=[], calls=[], screen={}, noted=False)
        out = self.builds("the third build")
        self.assertIn("\nIt is signed with the same certificate as the one that was there, and "
                      "macOS does not let it record the screen, so macOS was told to forget what "
                      "it kept of it.\nmacOS asks about the application JobOS now", out)
        self.assertNotIn(KEPT, out)
        self.assertEqual(self.asked(), [[APPLICATION, "screen"]])

    def test_two_signatures_that_cannot_be_read_are_not_taken_for_one(self):
        self.builds("the second build")
        self.forget()
        with mock.patch.object(macos_sign, "requirement", return_value=""):
            self.assertIn(FORGOTTEN, self.builds("the third build"))

    def test_the_first_application_of_a_mac_is_signed_with_it_too(self):
        shutil.rmtree(self.app)
        self.assertTrue(self.builds("the first of all").endswith(f"\n{NAMED}"))
        self.mac.change(screen={}, microphone={})
        self.client("allow")
        self.forget()
        self.assertTrue(self.builds("the next one").endswith(f"\n{KEPT}"))
        self.assertEqual(self.asked(), [])


@on_a_stand_in_mac
class WithoutTheCertificate(Signed):
    def test_a_build_is_made_all_the_same_and_the_person_hears_why_macos_asks(self):
        why = {"openssl": "`openssl` said: the stand-in for openssl fails",
               "security": "`security` said: the stand-in for security fails",
               "security import": "`security` said: the stand-in for import fails"}
        for number, (fails, said) in enumerate(why.items()):
            with self.subTest(fails):
                self.mac.change(fails=[fails])
                code, out, err = self.build(build=f"build {number}")
                self.assertEqual((code, err), (0, NONE_HERE.format(said)))
                self.assertEqual(self.signature(), ["-s", "-"])
                self.assertIn(FORGOTTEN, out)
                self.assertEqual(self.asked(), BOTH_ASKED)
                self.assertFalse(signing(paths.dirs()).exists())

    def test_once_it_can_be_made_it_is(self):
        self.mac.change(fails=["openssl"])
        self.build(build="the second build")
        self.mac.change(fails=[])
        self.forget()
        self.assertIn(FORGOTTEN, self.builds("the third build"))
        self.asked()
        self.assertTrue(self.builds("the fourth build").endswith(f"\n{KEPT}"))


@on_a_stand_in_mac
class WhereItCannotBeUsedNow(Signed):
    """The certificate of the Mac is there, and at this moment nothing can be signed with it. macOS
    would ask about an ad hoc build, and once more about the next one with the certificate."""

    def setUp(self):
        super().setUp()
        self.own = self.certificate()

    def moments(self, *names):
        """What is in the way, a program of `names` that stands still or a full disk, with what is
        said of it."""
        for name in names:
            yield (self.mac.standing(name),
                   f"`{name}` did not end within {macos_sign.SECONDS} seconds")
        full = OSError(errno.ENOSPC, "No space left on device")
        yield (mock.patch.object(macos_sign.Path, "write_text", side_effect=full),
               "No space left on device")

    def test_an_application_that_has_a_certificate_stays_as_it_is(self):
        """Also where `codesign` does not say how it is signed."""
        self.builds("the second build")
        self.forget()
        before = self.program.read_bytes()
        for hindered, why in self.moments("security", "codesign"):
            with self.subTest(why):
                with hindered:
                    said = self.build(build="the third build")
                self.assertEqual(said, (1, "", NOT_NOW.format(why, self.app,
                                                              signing(paths.dirs()))))
                self.assertEqual(self.program.read_bytes(), before)
                self.assertEqual((self.mac.calls("tccutil"), self.asked()), ([], []))
        self.assertTrue(self.builds("the third build").endswith(f"\n{KEPT}"))
        self.assertEqual((self.asked(), self.certificate()), ([], self.own))

    def test_one_that_is_signed_ad_hoc_and_the_first_one_of_all_are_built(self):
        for hindered, why in self.moments("security"):
            with self.subTest(why), hindered:
                code, out, err = self.build(build="the second build")
                self.assertEqual((code, err), (0, NONE_HERE.format(why)))
                self.assertIn(FORGOTTEN, out)
                shutil.rmtree(self.app)
                code, out, err = self.build(build="the first of all")
                self.assertEqual((code, err), (0, NONE_HERE.format(why)))
                self.assertTrue(out.endswith(f"\n{NAMED}"), out)
        self.assertEqual(self.certificate(), self.own)

    def test_one_whose_keychain_is_lost_is_not_waited_for(self):
        self.builds("the second build")
        self.own.keychain.unlink()
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(macos_sign.files, "write_atomic", side_effect=full):
            code, _, err = self.build(build="the third build")
        self.assertEqual((code, err), (0, NONE_HERE.format("No space left on device")))

    def test_nobody_is_kept_from_a_build_for_good(self):
        """Without the directory another certificate is made, and where none can be made either the
        application is signed ad hoc."""
        self.builds("the second build")
        for number, hindered in enumerate((contextlib.nullcontext(),
                                           self.mac.standing("security"))):
            with self.subTest(number=number), hindered:
                shutil.rmtree(signing(paths.dirs()))
                self.forget()
                code, out, _ = self.build(build=f"another build {number}")
                self.assertEqual((code, self.asked()), (0, BOTH_ASKED))
                self.assertIn(FORGOTTEN, out)


@on_a_stand_in_mac
class TheSignatureThatThePersonNames(Signed):
    def test_with_the_ad_hoc_signature_no_key_is_made(self):
        for name in ("the second build", "the third build"):
            with self.subTest(name):
                self.assertIn(FORGOTTEN, self.builds(name, JOBOS_SIGN_IDENTITY="-"))
                self.assertEqual(self.signature(), ["-s", "-"])
                self.assertEqual(self.asked(), BOTH_ASKED)
        self.assertEqual((self.mac.kept["made"], signing(paths.dirs()).exists()), (0, False))

    def test_with_a_certificate_of_their_own_no_other_is_made(self):
        self.assertIn(FORGOTTEN, self.builds("the second build", JOBOS_SIGN_IDENTITY="Mine"))
        self.assertEqual(self.signature(), ["-s", "Mine"])
        self.assertEqual(self.asked(), BOTH_ASKED)
        self.assertTrue(self.builds("the third build",
                                    JOBOS_SIGN_IDENTITY="Mine").endswith(f"\n{KEPT}"))
        self.assertEqual((self.asked(), self.mac.kept["made"]), ([], 0))

    def test_the_change_from_one_kind_to_another_is_a_question_of_macos(self):
        self.builds("the second build")
        self.asked()
        for identity in ("Mine", "-", ""):
            with self.subTest(identity):
                self.assertIn(FORGOTTEN, self.builds("the next one", JOBOS_SIGN_IDENTITY=identity))
                self.assertEqual(self.asked(), BOTH_ASKED)
        self.assertTrue(self.certificate().has_signed(self.app), "an empty name is none")


@on_a_stand_in_mac
class AnInterrupt(CtrlC):
    """The programs that make the certificate are in no group of the terminal's, so a Ctrl-C reaches
    the command alone, which ends them."""

    test_the_build_ends_with_one_sentence_and_leaves_nothing_behind = None
    test_the_wait_for_the_person_ends_with_one_sentence = None
    test_a_build_that_waits_for_the_person_says_what_the_wait_says = None
    test_at_every_moment_of_the_two_moves_one_application_is_in_place = None
    test_where_none_was_there_none_is_put_back = None
    test_the_setup_hears_of_it_and_ends_with_a_sentence_of_its_own = None

    def test_the_making_of_the_certificate_ends_with_the_sentence_of_the_build(self):
        status, _, err = self.leaves("helper", "build", at="openssl")
        self.assertEqual((status, err), (1, self.ENDED))
        self.assertEqual(self.program.read_bytes(), self.before)
        self.assertEqual(self.mac.kept["listed"], self.mac.kept["default"])
        left = [path.name for path in signing(paths.dirs()).iterdir()]
        self.assertEqual(left, [], "no key is left in the directory")


@on_a_stand_in_mac
class TheSetup(Building):
    """Step 4 of `jobos setup` builds the application that is missing, as the command does."""

    def test_the_application_is_signed_with_the_certificate_of_the_mac(self):
        shutil.rmtree(self.app)
        as_on_a_mac = needs._macos

        def check(cfg, system):
            return [need for need in as_on_a_mac(cfg, None) if need.what == needs.HELPER]

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(needs, "check", check), contextlib.chdir(self.home), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertTrue(setup.Setup(Person(["Yes"]), None, job="Acme Ltd",
                                        system="darwin").check())
        self.assertEqual(err.getvalue(), "")
        self.assertIn(NAMED, out.getvalue())
        self.assertTrue(macos_sign.identity(paths.dirs()).has_signed(self.app))
        self.assertEqual(self.mac.kept["asked"], [])


@on_a_stand_in_mac
class TheUpdate(AnUpdate):
    """`jobos update` on a Mac whose application an older JobOS has signed ad hoc. Its sources have
    changed with each update here."""

    def setUp(self):
        self.enterContext(mock.patch.object(subprocess, "Popen", forked.popen("mac.py")))
        super().setUp()
        openssl = mock.patch.object(macos_sign, "OPENSSL", "openssl")
        openssl.start()
        self.addCleanup(openssl.stop)
        del os.environ["JOBOS_SIGN_IDENTITY"]

    def next_update(self, name):
        """The first half of one more update, with an application from other sources."""
        self.mac.change(asked=[], calls=[])
        self.events.clear()
        os.environ["STAND_IN_BUILD"] = name
        (self.dirs.state / "helper.json").unlink(missing_ok=True)
        self.first_half()

    def test_the_change_to_the_certificate_says_that_it_is_the_last_time_and_why(self):
        out = self.finish()
        self.assertIn(STAYS.removesuffix("\n") + LAST_TIME, out)
        self.assertEqual(self.mac.kept["asked"], BOTH_ASKED)
        self.assertTrue(out.endswith(ALLOWED), out)

    def test_the_next_update_asks_nothing_and_tells_nobody_to_stay(self):
        self.finish()
        self.next_update("the third build")
        self.mac.change(open=[])        # as after a login
        out = self.finish()
        self.assertEqual(self.mac.kept["asked"], [])
        self.assertEqual(self.events, ["end client", "start client"])
        self.assertIn(KEPT, out)
        for word in ("stay at the", "last time", "macOS asks"):
            self.assertNotIn(word, out)
        self.assertIn("the third build", self.program.read_text(encoding="utf-8"))

    def test_the_certificate_is_there_before_anything_is_ended(self):
        """What is said rests on it, and a Mac that makes one slowly records meanwhile."""
        roles, run = [], macos_sign._run

        def noted(*words, **options):
            if words[0] == macos_sign.OPENSSL:
                roles.append(dict(self.roles))
            return run(*words, **options)

        with mock.patch.object(macos_sign, "_run", noted):
            self.finish()
        self.assertEqual(roles, [{"server": "entry", "client": "entry"}] * 2)

    def test_a_full_disk_ends_the_update_before_the_certificate_is_looked_up(self):
        """Nothing was changed, as the command says, and the next update asks nothing either."""
        self.finish()
        self.next_update("the third build")
        full = OSError(errno.ENOSPC, "No space left on device")
        with mock.patch.object(update, "_write_journal", side_effect=full), \
                mock.patch.object(macos_sign, "identity", side_effect=AssertionError("looked up")):
            code, _, err = self.run_command("--finish")
        self.assertEqual((code, self.events), (1, []))
        self.assertIn("the disk is full. Nothing was changed, and what runs goes on.", err)
        self.assertIn(KEPT, self.finish())
        self.assertEqual(self.mac.kept["asked"], [])

    def test_where_the_certificate_is_lost_the_person_is_told_to_stay_once_more(self):
        self.finish()
        self.next_update("the third build")
        (signing(self.dirs) / macos_sign.KEYCHAIN).unlink()
        self.assertIn(STAYS.removesuffix("\n") + LAST_TIME, self.finish())
        self.assertEqual(self.mac.kept["asked"], BOTH_ASKED)

    def test_where_it_cannot_be_used_now_nobody_is_asked_and_the_update_goes_on_later(self):
        self.finish()
        own = macos_sign.identity(self.dirs)
        self.next_update("the third build")
        for name in ("security", "codesign"):
            with self.subTest(name):
                self.events.clear()
                with self.mac.standing(name):
                    code, out, err = self.run_command("--finish")
                self.assertEqual((code, err), (1, NOT_NOW.format(
                    f"`{name}` did not end within {macos_sign.SECONDS} seconds", self.app,
                    signing(self.dirs)) + GOES_ON))
                self.assertNotIn("stay at the", out)
                self.assertNotIn("the third build", self.program.read_text(encoding="utf-8"))
                self.assertEqual(self.events, ["end client", "start client"])
        self.assertIn(KEPT, self.finish())
        self.assertIn("the third build", self.program.read_text(encoding="utf-8"))
        self.assertEqual((self.mac.kept["asked"], macos_sign.identity(self.dirs)), ([], own))

    def test_where_none_can_be_made_nothing_is_said_of_a_last_time(self):
        """Not where the application in place still has the certificate that was lost, either."""
        self.finish()
        (signing(self.dirs) / macos_sign.PASSWORD).unlink()
        self.mac.change(fails=["openssl"])
        for name in ("the third build", "the fourth build"):
            with self.subTest(name):
                self.next_update(name)
                code, out, err = self.run_command("--finish")
                self.assertEqual((code, err), (0, NONE_HERE.format(
                    "`openssl` said: the stand-in for openssl fails")))
                self.assertIn(STAYS, out)
                self.assertNotIn("last time", out)
                self.assertEqual(self.mac.kept["asked"], BOTH_ASKED)

    def test_with_a_signature_that_the_person_names_nothing_is_said_of_a_last_time(self):
        """Nor is anybody told to stay for a second build with one certificate, whoever has it."""
        self.finish()
        for number, (identity, asks) in enumerate((("-", True), ("-", True), ("Mine", True),
                                                   ("Mine", False), ("-", True))):
            with self.subTest(number=number, identity=identity), \
                    mock.patch.dict(os.environ, {"JOBOS_SIGN_IDENTITY": identity}):
                self.next_update(f"build {number}")
                out = self.finish()
                self.assertEqual(self.mac.kept["asked"], BOTH_ASKED if asks else [])
                self.assertEqual(out.count(STAYS), int(asks))
                self.assertNotIn("last time", out)

    def test_a_person_who_has_never_answered_is_asked_again(self):
        """macOS goes by the same as before, and the application says that it may not record."""
        self.mac.change(allows=[])
        self.assertEqual(self.run_command("--finish")[::2], (1, NOTHING))
        self.next_update("the third build")
        self.mac.change(allows=["microphone", "screen"], microphone={}, screen={}, noted=False)
        out = self.finish()
        self.assertEqual(self.mac.kept["asked"], BOTH_ASKED)
        self.assertTrue(out.endswith(ALLOWED), out)

    def test_an_application_that_is_not_built_costs_no_certificate(self):
        self.finish()
        shutil.rmtree(signing(self.dirs))
        self.first_half()
        self.finish()
        self.assertFalse(signing(self.dirs).exists())


@on_a_stand_in_mac
class WhatIsMade(Signed):
    def test_nothing_is_made_for_a_build_that_cannot_be_made(self):
        for hinders in (lambda: self.mac.change(tools=False),
                        lambda: (self.mac.change(tools=True), self.recorder())):
            hinders()
            self.assertEqual(self.build()[0], 1)
            self.assertFalse(signing(paths.dirs()).exists())

    def test_on_another_system_there_is_neither_a_build_nor_a_certificate(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(macos_build.build(None, "linux"), 0)
        self.assertFalse(signing(paths.dirs()).exists())

    def test_the_key_is_made_once_for_the_builds_at_two_places(self):
        elsewhere = self.home / "elsewhere"
        self.builds("here")
        self.build("--to", str(elsewhere), build="there")
        self.assertEqual(self.mac.kept["made"], 1)
        self.assertEqual(*(macos_sign.requirement(place / macos.BUNDLE)
                           for place in (self.app.parent, elsewhere)))
        held = json.loads((signing(paths.dirs()) / macos_sign.KEYCHAIN).read_text(encoding="utf-8"))
        self.assertEqual(len(held["identities"]), 1)


if __name__ == "__main__":
    unittest.main()
