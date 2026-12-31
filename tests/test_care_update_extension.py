"""`jobos update` on GNOME with Wayland: JobOS's extension of the desktop becomes the one of the
installed JobOS, and the command says at its end when that one counts."""

from jobos.client.recorder import gnome_extension
from tests.care_update_support import NEW
from tests.gnome_stand_in import Gnome
from tests.test_care_update_another import Another
from tests.test_gnome_extension import INSTALL, UUID, on_linux

CHANGED = ("JobOS's extension of the desktop has changed. Log out and in once, and the new one "
           "counts.\n")
OLDER = "// the extension of an older JobOS\n"


@on_linux
class OnGnome(Gnome, Another):
    """A login in which the extension of an older JobOS runs."""

    def setUp(self):
        super().setUp()
        gnome_extension.install()
        self.script = self.place / "extension.js"
        self.logs_in()

    def start_by_entry(self, role):
        super().start_by_entry(role)
        if role == "client":
            gnome_extension.refresh()       # as the recorder does before it records

    def updated(self, first_half=True):
        """Both roles run from the older JobOS, and the newer one is installed."""
        self.forget()
        self.set_up()
        self.script.write_text(OLDER, encoding="utf-8")
        if first_half:
            self.first_half()
        self.installed = NEW
        self.ran()

    def is_new(self):
        return self.script.read_bytes() == (gnome_extension.SOURCE / "extension.js").read_bytes()

    def test_that_it_has_changed_is_the_last_word(self):
        """After uv, and where the second half is the whole command, as behind the install line."""
        for first_half in (True, False):
            with self.subTest(first_half=first_half):
                self.updated(first_half)
                self.assertTrue(self.finish().endswith(f"\n{CHANGED}"))
                self.assertTrue(self.is_new())
                self.assertEqual(self.ran(), INSTALL)       # once, and not by the recorder again
                self.assertNotIn(CHANGED, self.finish())

    def test_one_that_a_newer_gnome_does_not_run_is_in_use_too(self):
        self.logs_in(runs=False)
        self.updated()
        self.assertTrue(self.finish().endswith(CHANGED))

    def test_on_another_desktop_nothing_is_said(self):
        """The new one is there for the next login on GNOME all the same."""
        for what, change in {
                "GNOME on X11": lambda: setattr(self, "session", "x11"),
                "nobody at the screen": lambda: setattr(self, "session", "none"),
                "KDE Plasma": lambda: (setattr(self, "session", "wayland"),
                                       self.bus.says.pop("ShellVersion"))}.items():
            with self.subTest(what):
                change()
                self.updated()
                self.assertNotIn("extension", self.finish())
                self.assertTrue(self.is_new())

    def test_of_one_that_is_not_in_use_nothing_is_said(self):
        for what, change in {
                "switched off": {"enabled_extensions": []},
                "on the list of those that are": {"disabled_extensions": [UUID]},
                "with all the others": {"disable_user_extensions": True}}.items():
            with self.subTest(what):
                was = self.settings()
                self.settings(**change)
                self.logs_in()
                self.updated()
                self.assertNotIn("extension", self.finish())
                self.settings(**was)

    def test_of_one_that_waits_for_its_first_login_nothing_is_said(self):
        """Whoever has installed it in this login knows what it waits for."""
        gnome_extension.remove()
        self.bus.windows = OSError("nobody")
        gnome_extension.install()
        self.updated()
        self.assertNotIn("extension", self.finish())

    def test_where_there_is_none_it_is_not_installed(self):
        self.updated()
        gnome_extension.remove()
        self.ran()
        self.assertNotIn("extension", self.finish())
        self.assertEqual(self.ran(), [])
        self.assertFalse(self.place.exists())

    def test_after_the_next_login_nothing_is_said(self):
        """Also where the update did not come to its end before that."""
        self.updated()
        gnome_extension.refresh()
        self.logs_in()
        self.ran()
        self.assertNotIn("extension", self.finish())
        self.assertEqual(self.ran(), [])

    def test_the_one_of_another_jobos_is_left(self):
        self.updated()
        self.has("client")
        self.assertNotIn(CHANGED, self.finish())
        self.assertEqual((self.script.read_text(encoding="utf-8"), self.ran()), (OLDER, []))

    def test_what_gnome_refuses_hinders_no_update(self):
        for command in ("gnome-extensions install", "gsettings get"):
            with self.subTest(command):
                self.bus.windows = OSError("nobody")
                self.updated()
                self.fails(command)
                self.assertNotIn("extension", self.finish())
                self.assert_in_line()
