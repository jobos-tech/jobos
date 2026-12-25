"""Which JobOS wrote the recorder's status."""

import json
import signal
import unittest
from unittest import mock

from jobos import about
from jobos.client.recorder import supervisor as S
from tests import test_recorder_supervisor as shared


class TheStatusNamesTheJobOS(shared.Case):
    def passes(self, made, count):
        """Let the recorder make `count` passes without a screen to record, and end. Gives
        its status file as each pass left it, and as the end did."""
        written, write = [], made.write_status

        def writing(status):
            write(status)
            with open(self.cfg["status_path"], encoding="utf-8") as source:
                written.append(json.load(source))
            made.stop_flag = len(written) >= count

        for number in (signal.SIGTERM, signal.SIGINT):
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        with mock.patch.object(made, "write_status", writing), \
                mock.patch.object(S, "desktop_signal", return_value=""), \
                mock.patch.object(S.time, "sleep"):
            self.assertEqual(made.run(), 0)
        return written

    def test_every_status_has_what_the_jobos_said_of_itself_when_the_recorder_started(self):
        """It is asked once. The answer for a JobOS that is installed under the running
        recorder later would be that of another JobOS than the one that runs."""
        with mock.patch.object(about, "version", side_effect=[
                "0.0.1 (7f424b4)", "0.0.2 (89abcde)"]) as asked:
            written = self.passes(self.new_ring(), 3)
        self.assertEqual([status["jobos"] for status in written], ["0.0.1 (7f424b4)"] * 4)
        asked.assert_called_once_with()
        self.assertEqual([status["version"] for status in written], [S.VERSION] * 4,
                         "the number of the file's form, as before")


if __name__ == "__main__":
    unittest.main()
