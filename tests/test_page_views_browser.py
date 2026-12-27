"""The page's views in a headless Chrome: what the entry module gives them, and what it keeps.

`tests/test_page_modules.py` reads how the page's script is divided into files. Here the script
runs. A view gets the object `page`, and with it everything that it may do outside its own
section, so a file of the test stands in the place of a view, takes that object and hands it to the
steps of the test.

The Chrome is the one of `tests/test_page_browser.py`, and the page is driven as in
`tests/test_page2_bars.py`. What the steps found is kept in the storage of the tab as well, so that
they go on where the page is loaded again.

Where no Chrome is found, or the one found does not start, the tests are skipped.
"""

import json
import unittest
from unittest import mock

from jobos.server import app, page
from tests.test_page2_bars import DAY, Driven
from tests.test_page_browser import chrome
from tests.test_page_tasks_browser import UNREACHABLE, filed
from tests.test_server_tasks import Clock

SIGN_IN = ("This page shows what a JobOS server has recorded. To open it, run jobos server page on "
           "this computer and use the address that it prints.")
SIGNED_OUT = ("This browser is no longer signed in. A sign-in lasts twelve hours and ends when the "
              "server starts again. Run jobos server page and use the address that it prints.")

LINES = """
(function () {
  const WHO = /*WHO*/;
  const seen = JSON.parse(sessionStorage.getItem("seen") || "{}");
  /*UNTIL*/
  const real = window.fetch;
  function byId(name) {
    return document.getElementById(name);
  }
  /* The words of the address. */
  function words() {
    return Object.fromEntries(new URLSearchParams(location.hash.slice(1)));
  }
  /* What this tab keeps of the sign-in, as the page wrote it. */
  function kept() {
    return sessionStorage.getItem("jobos-page-key");
  }
  /* Wait until the page is signed in, or says why it is not. */
  function begun() {
    return until("the end of the sign-in", function () {
      return !byId("choose").hidden || byId("said").textContent.indexOf("needs its script") < 0 &&
        byId("said").textContent;
    });
  }
  /* Load the page again, and take the steps from their beginning there. */
  async function again() {
    sessionStorage.setItem("seen", JSON.stringify(seen));
    location.reload();
    await sleep(60000);
  }
  run(async function () {
    /*STEPS*/
  });
}());
"""

STAND_IN = b"""
export function init(page) { window.page = page; }
export function show(words) { }
export function leave(over) { }
"""
"""A view that hands the object it gets to the steps."""


class Viewed(Driven):
    """A server with a job on which a computer recorded an hour, had a meeting and has a task."""

    LINES = LINES

    @classmethod
    def records(cls):
        cls.paired("laptop", "laptop", "e00000")
        cls.recorded("laptop", "08:00", "09:00")
        cls.met("laptop", "08:10", "08:30", "Good morning.")
        cls.task = filed(cls.store, Clock(), cls.who["laptop"], 5, "Please send the report.")
        cls.who["task"] = str(cls.task)
        whole = page.file
        cls.instead(page, "file", lambda name: cls.sent(name, whole(name)))

    @classmethod
    def instead(cls, holder, name, stand_in):
        """Have `stand_in` in the place of what `holder` calls `name`, until the class ends."""
        patch = mock.patch.object(holder, name, stand_in)
        patch.start()
        cls.addClassCleanup(patch.stop)

    @classmethod
    def sent(cls, name, data):
        """What the server sends as the page's file `name`, which holds `data`."""
        return data


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Given(Viewed):
    """The object `page`. No view changes anything yet, and the server refuses a page key every
    change, so one address stands in the script here that it does not have, and the server lets a
    change through to that one."""

    ASKED = 'reader: "/v1/owner/jobs/{job}/reader"'

    STEPS = """
    await until("the object that a view gets", function () { return window.page; });
    const page = window.page;
    const common = await import("/page/common.js");
    async function refused(name) {
      try {
        await page.change(name, { job: "acme", task: WHO.task }, { why: "dismissed" });
        return "not refused";
      } catch (trouble) {
        return { is: trouble instanceof common.Trouble, answer: trouble.answer || null,
                 says: common.sentence(trouble) };
      }
    }
    seen.job = page.job();
    seen.changes = page.changes();
    seen.kept = JSON.parse(kept());
    seen.closed = await page.change("close", { job: "acme", task: WHO.task }, { why: "dismissed" });
    seen.refused = await refused("task");
    window.fetch = function () { return Promise.reject(new TypeError("no answer")); };
    seen.alone = await refused("close");
    seen.still = Boolean(kept());
    window.fetch = function () {
      return Promise.resolve(new Response("{\\"error\\": \\"unauthorized\\"}", { status: 401 }));
    };
    seen.unknown = await refused("close");
    seen.after = [kept(), byId("said").textContent, page.changes()];
    """

    @classmethod
    def records(cls):
        super().records()
        cls.changed = []
        admits, route = page.admits, page.route

        def admitted(handler, method, path, forwarded):
            if method == "POST" and path.endswith("/close"):
                bearer = app._bearer(handler.headers.get("Authorization"))
                cls.changed.append((path, handler.service.page.holds(bearer),
                                    handler.headers.get("Content-Type"),
                                    handler.headers.get("Origin")))
                return True
            return admits(handler, method, path, forwarded)

        def routed(handler, method, path):
            found = route(handler, method, path)
            if path == "/v1/page/session":
                status, answer = found
                found = status, {**answer, **cls.ANSWERS}
            return found
        cls.instead(page, "admits", admitted)
        cls.instead(page, "route", routed)

    ANSWERS = {}        # what the server says of a new key beside what it says today

    @classmethod
    def sent(cls, name, data):
        if name == "page.js":
            before, found, after = data.decode().partition(cls.ASKED)
            assert found
            return (f'{before}{found}, close: "/v1/owner/jobs/{{job}}/tasks/{{task}}/close"'
                    f"{after}").encode()
        return STAND_IN if name == "tasks.js" else data

    def test_a_change_is_sent_as_json_with_the_key_and_the_pages_own_origin(self):
        self.assertEqual(self.changed, [(f"/v1/owner/jobs/acme/tasks/{self.task}/close", True,
                                         "application/json", f"http://127.0.0.1:{self.port}")])
        self.assertEqual((self.seen["closed"]["task"]["state"], self.seen["closed"]["task"]["why"]),
                         ("closed", "dismissed"), "the JSON of the answer")

    def test_a_change_that_is_refused_raises_a_trouble_with_the_whole_refusal(self):
        said = "a page key reads what the page shows and nothing else"
        self.assertEqual(self.seen["refused"], {
            "is": True, "answer": {"error": "page_reads", "message": said},
            "says": f"The server answered: {said}."})

    def test_a_change_without_an_answer_says_so_and_leaves_the_page_signed_in(self):
        self.assertEqual((self.seen["alone"], self.seen["still"]),
                         ({"is": True, "answer": None, "says": UNREACHABLE}, True))

    def test_a_change_with_a_key_that_the_server_does_not_know_signs_the_page_out(self):
        self.assertEqual(self.seen["unknown"]["says"], SIGNED_OUT)
        self.assertEqual(self.seen["after"], [None, SIGNED_OUT, False])

    def test_a_view_is_told_the_job_and_whether_the_sign_in_may_change_something(self):
        self.assertEqual(self.seen["job"], {"slug": "acme", "name": "Acme Ltd", "zone": None})
        self.assertIs(self.seen["changes"], self.ANSWERS.get("changes") is True)

    def test_the_tab_keeps_the_key_and_whether_it_may_change_something(self):
        self.assertEqual(sorted(self.seen["kept"]), ["changes", "key"])
        self.assertIs(self.seen["kept"]["changes"], self.ANSWERS.get("changes") is True)
        self.assertTrue(self.service.page.holds(self.seen["kept"]["key"]))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class GivenAKeyThatChanges(Given):
    """The same from a server that says of a key that it may change something."""

    ANSWERS = {"changes": True}


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Kept(Viewed):
    """What a tab finds in its storage when it loads the page without a ticket."""

    # `KEY` stands for a key that the server knows.
    HELD = {
        "both": '{"key": "KEY", "changes": true}',
        "without a word on changes": '{"key": "KEY"}',
        "with another word on changes": '{"key": "KEY", "changes": "true"}',
        "the key alone": "KEY",
        "a text": '"KEY"',
        "a list": '["KEY"]',
        "null": "null",
        "no key": '{"changes": true}',
        "a key that is no text": '{"key": ["KEY"]}',
        "nothing": "",
    }

    STEPS = """
    const held = /*HELD*/;
    await begun();
    if (!seen.key) {
      seen.key = JSON.parse(kept()).key;
    } else {
      seen.said[seen.trying] = byId("choose").hidden ? byId("said").textContent
        : ["signed in", window.page.changes()];
    }
    seen.said = seen.said || {};
    seen.trying = Object.keys(held).filter(function (name) { return !(name in seen.said); })[0];
    if (seen.trying) {
      sessionStorage.setItem("jobos-page-key", held[seen.trying].replace("KEY", seen.key));
      await again();
    }
    """

    @classmethod
    def steps(cls):
        return cls.STEPS.replace("/*HELD*/", json.dumps(cls.HELD))

    @classmethod
    def sent(cls, name, data):
        return STAND_IN if name == "tasks.js" else data

    def test_what_is_no_key_with_its_word_on_changes_counts_as_no_key(self):
        said = self.seen["said"]
        self.assertEqual(sorted(said), sorted(self.HELD))
        self.assertEqual({name: found for name, found in said.items() if found != SIGN_IN},
                         {"both": ["signed in", True],
                          "without a word on changes": ["signed in", False],
                          "with another word on changes": ["signed in", False]})


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class Clocks(Viewed):
    """`clock.js`, by the clock of the browser, which is that of UTC here. One that is changed
    stands in for it where a test asks when it is."""

    TURN = DAY + 3 * 3600 + 1234

    STEPS = """
    const clock = await import("/page/clock.js");
    const day = /*DAY*/;
    const turn = /*TURN*/;
    seen.whose = clock.whose();
    seen.days = [clock.dayOf(day), clock.dayOf(day - 1), clock.dayOf(),
      clock.startOf("2026-03-14"), clock.moved("2026-03-01", -1), clock.moved("2026-12-31", 1)];
    seen.today = new Date().toISOString().slice(0, 10);
    seen.none = [null, "", "2026-02-30", "2026-3-14", "today"].map(clock.startOf);
    seen.steady = [clock.offset(day), clock.turns(day, day + 86400)];
    /* A clock that no place has: at that moment it is put back by one second. */
    Date.prototype.getTimezoneOffset = function () {
      return this.getTime() < turn * 1000 ? 0 : 1 / 60;
    };
    seen.offsets = [clock.offset(turn - 1), clock.offset(turn)];
    seen.turns = [[day, day + 86400], [turn - 1, turn + 1], [turn - 0.5, turn + 0.5],
      [turn, day + 86400], [day, turn]].map(function (stretch) {
        return clock.turns(stretch[0], stretch[1]);
      });
    """

    @classmethod
    def steps(cls):
        return cls.STEPS.replace("/*TURN*/", str(cls.TURN))

    def test_a_day_is_known_by_its_date_and_its_first_second(self):
        self.assertEqual(self.seen["days"], ["2026-03-14", "2026-03-13", self.seen["today"], DAY,
                                             "2026-02-28", "2027-01-01"])
        self.assertEqual(self.seen["none"], [None] * 5, "none of these is a day")

    def test_it_says_whose_clock_it_is(self):
        self.assertEqual(self.seen["whose"], "Times are this browser's clock.")

    def test_the_offset_is_that_of_the_moment_and_a_change_of_it_is_found_to_the_second(self):
        self.assertEqual(self.seen["steady"], [0, []])
        self.assertEqual(self.seen["offsets"], [0, -1])
        self.assertEqual(self.seen["turns"], [[self.TURN]] * 3 + [[], []],
                         "a stretch that begins or ends with the change has one offset")


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class NoAnswer(Viewed):
    """The server stops answering while one of its earlier answers is still on its way. The page
    asks by itself here, once a minute: at the first minute what the readers reported takes
    seventy seconds, and from then on nothing is answered."""

    STEPS = """
    await until("the task", function () { return document.querySelector("#open .task"); });
    let late = 0;
    window.fetch = function (address, more) {
      if (late) {
        return Promise.reject(new TypeError("no answer"));
      }
      if (String(address).indexOf("/reader?") < 0) {
        return real.call(window, address, more);
      }
      late = 1;
      return sleep(70000).then(function () {
        late = 2;
        return real.call(window, address, more);
      });
    };
    seen.said = [];
    for (const wait of [60000, 60000, 15000]) {
      await sleep(wait);
      seen.said.push([late, byId("awaited").textContent]);
    }
    """

    BUDGET = 180_000

    def test_an_answer_from_before_does_not_take_the_sentence_away(self):
        self.assertEqual(self.seen["said"], [[1, ""], [1, UNREACHABLE], [2, UNREACHABLE]])


if __name__ == "__main__":
    unittest.main()
