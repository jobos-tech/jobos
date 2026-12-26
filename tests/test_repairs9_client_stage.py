"""The stage of the tests of `install.ps1`, for an account that names directories of its own for
what programs keep. PowerShell reads a file below its cache directory at each start and writes it
anew at each end. With the account's directory the PowerShells of several runs of the tests would
share that file, and a run would change what the account keeps.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import test_install_scripts as scripts

NAMES = ("XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")


class TheAccount(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.places = {name: Path(tmp.name, name) for name in NAMES}
        for place in self.places.values():
            place.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {
            name: str(place) for name, place in self.places.items()}))
        # The class is not imported by its name, which would run its tests here once more.
        self.stage = scripts.InstallPs1()
        self.addCleanup(self.stage.doCleanups)
        self.stage.setUp()

    def test_powershell_is_told_of_none_of_the_accounts_directories(self):
        handed = self.stage.environment({})
        for name in NAMES:
            with self.subTest(name):
                place = handed.get(name)
                self.assertTrue(place is None or Path(place).is_relative_to(self.stage.tmp), place)

    @unittest.skipIf(scripts.WINDOWS, "PowerShell does not go by these names on Windows")
    @unittest.skipUnless(scripts.POWERSHELL, "needs PowerShell")
    def test_a_run_of_the_script_leaves_the_accounts_directories_empty(self):
        self.stage.stand_in("uv", self.stage.bin)
        code, _, err = self.stage.run_script()
        self.assertEqual(code, 0, err)
        for name, place in self.places.items():
            with self.subTest(name):
                self.assertEqual([str(path.relative_to(place)) for path in place.rglob("*")], [])


if __name__ == "__main__":
    unittest.main()
