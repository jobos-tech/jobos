"""The whole way of a ready reply to the icon: the real server, the reader's real worker, the file
between the two and the real menu. Only Chrome and the face are stand-ins."""

import unittest
from unittest import mock

from jobos import autostart
from jobos.client import icon, icon_menu, watch
from jobos.client.reader import run
from jobos.server import clock, drafts
from tests import test_reader_run_worker as worker
from tests.test_icon_process import Shows
from tests.test_icon_watch import Clock
from tests.test_reader_teams import at


class Joined(worker.Case):
    def named(self):
        """The number of the person's tasks and the replies that are ready, as the reader has them
        for the icon."""
        return run.yours(self.dirs, int(run.time.time()))[:2]

    def looked_at(self, task):
        """An agent that can send no message looks at a task by itself, because the person asked for
        it, and stores a reply."""
        now = self.store.clock()
        drafts.ask(self.store, "acme", task, None, now, "page")
        look = self.store.looks.next("acme", False, now)["look"]
        by = clock.of(self.store, "acme")
        drafts.for_look(self.store, self.tmp, "acme", look, by)
        found = drafts.settle(self.store, self.tmp, "acme", {
            "tasks": [task], "outcome": "reply", "text": "It is 1,204.", "writer": "look",
            "look": look}, by, now)
        self.assertEqual(found["left"], [])

    def test_a_reply_that_is_ready_reaches_the_person_once(self):
        self.site.words[at(4)] = {
            "text": "User Name, could you send me the count of the north shelves, please?"}
        self.worker.step()
        [task] = [one["id"] for one in self.tasks.tasks("acme", "open")]
        self.minute()
        self.assertEqual(self.named(), (1, ()))
        self.looked_at(task)
        self.minute()
        self.assertEqual(self.named(), (1, (task,)))
        face = Shows()

        def words():
            """The notifications that the face was given in the next steps of the icon."""
            face.given.clear()
            for _ in range(20):
                made.step()
            return [one for one in face.given if not isinstance(one, icon.Shown)]

        with mock.patch.object(icon, "time", Clock(monotonic=lambda: face.now)), \
                mock.patch.object(icon, "_locked", lambda: self.locked), \
                mock.patch.object(autostart, "_system", lambda: "linux"), \
                mock.patch.object(watch.Watch, "look", lambda *look: None), \
                mock.patch.object(icon_menu.Menu, "server", lambda menu, known: {"port": 1}), \
                mock.patch("jobos.client.cli._held", lambda dirs: True):
            made = icon.Icon(self.dirs, face)
            self.locked = True
            self.assertEqual(words(), [])
            self.assertEqual([item.text for item in made.shown.menu][-2:],
                             ["1 task of acme is yours", "Open the page of today"])
            self.locked = False
            self.assertEqual(words(), [("acme: a reply is ready", f"Task {task}")])
            self.minute()
            self.assertEqual(self.named(), (1, ()), "the server names it once")
            self.assertEqual(words(), [])


if __name__ == "__main__":
    unittest.main()
