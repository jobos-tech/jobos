"""What everybody who reads a transcript is told of a stretch that could not be made into words: a
person on the page, the agent by its tool, and whoever reads the record that the daily pass writes.
It is the line that the server's own command prints."""

import json
import re
import unittest
from unittest import mock

from jobos import ring
from jobos.hermes_plugin import tools
from jobos.server import clock, transcribe
from tests.test_fast_words_transcript import BEGAN, OfAMeeting, turn
from tests.test_hermes_plugin_evening import SKILL, Context, load
from tests.test_page2_bars import DAY, Driven
from tests.test_page2_bars import clock as seconds
from tests.test_page_browser import chrome

P = ring.PERIOD
TOKEN = "the-owner-token-of-tests"

LOST = "The file of this recording is missing from the archive."
CUT = "The recognizer ended with status 9."
NOTHING = "Nothing was said in this meeting that the recognizer made out."


def could_not(reason):
    """What a line says of a stretch, behind its times."""
    return f"this stretch could not be made into words: {reason}"


class AsTheAgentIsTold(OfAMeeting):
    """A meeting of six recordings from 10:30 to 11:00, by the clock of a job in UTC."""

    PART = ("Part {} of {}. `me` is the person at the recorded computer, `them` the others in the "
            "meeting.")

    def setUp(self):
        super().setUp()
        self.store.job_settings.change("acme", {"zone": "UTC"}, "command")
        self.service.owner_token = TOKEN
        self.listening()
        token = self.tmp / "owner-token"
        token.write_text(TOKEN, encoding="utf-8")
        self.settings = {"job": "acme", "token_file": str(token),
                         "server": f"http://127.0.0.1:{self.port}"}

    def heard(self, *lost, turns=lambda number: [turn(10, 12, f"file {number}")]):
        """Every recording of the meeting was heard but those with the numbers `lost`."""
        for number in range(6):
            if number in lost:
                self.fails(number, CUT, LOST)
            else:
                self.say(number, *turns(number))
        self.assertEqual(self.stands(), ("ready", None))

    def call(self, **args):
        context = Context(self.settings)
        load(context)
        return json.loads(context.tools["jobos_transcript"][2](
            {"meeting": self.meeting()["id"], **args}))

    def test_the_line_of_the_servers_own_command_stands_in_its_place(self):
        self.heard(1, turns=lambda number: [turn(0, 2, f"file {number}")])
        answer = self.call()
        self.assertEqual(answer["text"].splitlines(), [
            "10:30:00 them: file 0", f"10:35 to 10:40: {could_not(LOST)}",
            "10:40:00 them: file 2", "10:45:00 them: file 3", "10:50:00 them: file 4",
            "10:55:00 them: file 5"])
        printed = transcribe.lines(self.transcript(), clock.of(self.store, "acme"))
        self.assertEqual(answer["text"].splitlines()[1], printed[1])

    def test_it_stands_before_what_was_said_from_the_same_second_on(self):
        """The recorder wrote on in the first file while the next one had begun."""
        self.heard(1, turns=lambda number: [turn(300, 301, "still here")] if not number else [])
        self.assertEqual(self.call()["text"].splitlines(), [
            f"10:35 to 10:40: {could_not(LOST)}", "10:35:00 them: still here"])

    def test_every_part_says_how_much_is_missing_and_that_it_belongs_into_the_record(self):
        """Also a later part, with which a run can begin."""
        self.heard(1, turns=lambda number: [turn(at, at + 5, "a sentence of the meeting")
                                            for at in range(0, 300, 10)])
        missing = (" 5 minutes of this meeting could not be made into words, 10:35 to 10:40. "
                   "Say so in what you write of it.")
        with mock.patch.object(tools, "PART_CHARACTERS", 4000):
            self.assertEqual(self.call(part=2)["note"], self.PART.format(2, 2) + missing)
            first = self.call()
        self.assertEqual(first["note"], self.PART.format(1, 2)
                         + " Ask for part 2 for what follows." + missing)
        self.assertLessEqual(len(first["text"]), 4000)

    def test_a_line_counts_into_the_parts_like_every_other(self):
        self.heard(5, turns=lambda number: [turn(10, 12, "yes")])
        whole = len(self.call()["text"])
        for limit, parts in ((whole + 1, 1), (whole, 2)):
            with self.subTest(limit=limit), mock.patch.object(tools, "PART_CHARACTERS", limit):
                self.assertEqual(self.call()["parts"], parts)

    def test_the_minutes_of_several_stretches_are_added_and_those_that_touch_are_one(self):
        for lost, says in (((1, 2), "10 minutes of this meeting could not be made into words, "
                                    "10:35 to 10:45."),
                           ((1, 3), "10 minutes of this meeting could not be made into words, "
                                    "10:35 to 10:40 and 10:45 to 10:50."),
                           ((0, 2, 4, 5), "20 minutes of this meeting could not be made into "
                                          "words, 10:30 to 10:35, 10:40 to 10:45 and 10:50 to "
                                          "11:00.")):
            with self.subTest(lost=lost):
                self.heard(*lost)
                answer = self.call()
                self.assertTrue(answer["note"].endswith(
                    f"the others in the meeting. {says} Say so in what you write of it."),
                    answer["note"])
                self.assertEqual(answer["text"].count("could not be made into words"), len(lost))

    def test_a_short_stretch_is_one_minute_and_no_less(self):
        by = tools.given("acme", {"zone": "UTC", "known": True, "now": BEGAN, "offsets": [[0, 0]]})
        for length, minutes in ((3, "1 minute"), (29, "1 minute"), (89, "1 minute"),
                                (91, "2 minutes")):
            with self.subTest(length=length):
                said = tools.without_words([{"start": BEGAN, "end": BEGAN + length}], by)
                self.assertTrue(said.startswith(f"{minutes} of this meeting could"), said)

    def test_a_meeting_of_which_nothing_else_was_made_out_says_both(self):
        self.heard(1, turns=lambda number: [])
        answer = self.call()
        self.assertEqual((answer["text"], answer["parts"]),
                         (f"10:35 to 10:40: {could_not(LOST)}", 1))
        self.assertEqual(answer["note"], f"{NOTHING} 5 minutes of this meeting could not be made "
                                         "into words, 10:35 to 10:40. Say so in what you write "
                                         "of it.")

    def test_where_nothing_is_missing_no_word_is_said_of_it(self):
        self.heard()
        answer = self.call()
        self.assertEqual(answer["note"], self.PART.format(1, 1))
        self.assertNotIn("could not", json.dumps(answer))
        self.heard(turns=lambda number: [])
        answer = self.call()
        self.assertEqual((answer["text"], answer["note"]), ("", NOTHING))

    def test_a_server_that_does_not_know_of_such_stretches_is_read_as_before(self):
        self.heard()
        whole = tools.Server.about_job

        def older(server, *words, **more):
            answer = json.loads(whole(server, *words, **more))
            answer.pop("missing", None)
            return json.dumps(answer).encode()

        with mock.patch.object(tools.Server, "about_job", older):
            self.assertEqual(self.call()["note"], self.PART.format(1, 1))

    def test_a_reason_of_several_lines_is_one_line_of_the_transcript(self):
        """The error of a package can have some."""
        self.heard(1, turns=lambda number: [])
        self.fails(1, "The transcription failed: Offline: no answer.\n\n  Try again:\r\n later.")
        line = ("10:35 to 10:40: " + could_not(
            "The transcription failed: Offline: no answer. Try again: later."))
        self.assertEqual(transcribe.lines(self.transcript(), clock.of(self.store, "acme")), [line])
        self.assertEqual(self.call()["text"], line)

    def test_the_end_is_given_to_the_nearest_minute_by_everybody_alike(self):
        by = clock.of(self.store, "acme")
        theirs = tools.given("acme", {"zone": "UTC", "known": True, "now": BEGAN,
                                      "offsets": [[0, 0]]})
        for end, minute in ((29, "10:30"), (30, "10:31"), (89, "10:31"), (90, "10:32"),
                            (299, "10:35"), (302, "10:35")):
            with self.subTest(end=end):
                hole = {"start": BEGAN, "end": BEGAN + end, "reason": LOST}
                line = f"10:30 to {minute}: {could_not(LOST)}"
                self.assertEqual(transcribe.lines({"turns": [], "missing": [hole]}, by), [line])
                self.assertIn(f"words, 10:30 to {minute}. ", tools.without_words([hole], theirs))


class TheDailyPass(unittest.TestCase):
    def test_the_record_of_a_meeting_names_a_stretch_without_words(self):
        said = " ".join(SKILL.read_text(encoding="utf-8").split())
        step = said.split(" 2. **", 1)[1].split(" 3. **", 1)[0]
        order = [step.index(words) for words in (
            "The text begins with one to three sentences",
            "where a line of the transcript says that a stretch could not be made into words, the "
            "record names that stretch with its times.",
            "Where the transcript says that nothing was said")]
        self.assertEqual(order, sorted(order))


@unittest.skipUnless(chrome(), "needs a Chrome; JOBOS_TEST_CHROME names one")
class OnThePage(Driven):
    """Two meetings on one computer, of which a recording each could not be made into words. In the
    second one nothing else was made out."""

    REASONS = {"08:10": LOST, "09:05": "<b>No</b> words & no room in /" + 30 * "recordings" + "."}
    # How long the lost recordings are. The end of the second is half a minute behind a whole one.
    LENGTHS = {"08:10": P - 1, "09:05": 90}

    @classmethod
    def records(cls):
        cls.paired("laptop", "laptop", "e00000")
        cls.recorded("laptop", "08:00", "10:00")
        cls.talked("08:05", 3, "08:10", [turn(20, 22, "Good morning."), turn(30, 32, "Yes.", "me"),
                                         turn(300, 301, "Still here.")])
        cls.talked("09:00", 3, "09:05", [])

    @classmethod
    def talked(cls, first, count, lost, turns):
        """A meeting of `count` recordings from `first` on. The one at `lost` failed, and each of
        the others has these turns."""
        client, start = cls.who["laptop"], DAY + seconds(first)
        for begins in range(start, start + count * P, P):
            name = ring.segment_name("a", begins)
            length = cls.LENGTHS[lost] if begins == DAY + seconds(lost) else P - 1
            cls.store.record_segment(client, "acme", name, "a", begins, 1000, "0" * 64,
                                     ended=begins + length)
            cls.store.note_sound(client, "acme", name, begins, "0" * 64,
                                 {"far": 900_000, "near": 60_000, "seconds": 300.0})
            file = cls.store.segment(client, name)
            if begins == DAY + seconds(lost):
                for _ in range(2):
                    cls.store.heard.failed(file, cls.REASONS[lost])
            else:
                cls.store.heard.write(file, {"turns": turns, "seconds": 300.0, "engine": "example",
                                             "model": None, "language": None})
        cls.store.set_meetings("acme", client, start, [
            {"start": start, "end": start + count * P, "sound": first * 12 + "0000"}])

    STEPS = """
    async function read(text) {
      const before = one("#turns").textContent;
      location.hash = link("acme", 0, WHO.laptop, text);
      await until("the transcript of another meeting", function () {
        const now = one("#turns").textContent;
        return now && now !== before;
      });
      return { heard: one("#heard").textContent, lines: all("#turns li").map(function (item) {
        const button = item.querySelector("button");
        return { text: item.textContent, button: Boolean(button), inside: item.children.length,
                 current: Boolean(button) && button.getAttribute("aria-current") === "true" };
      }) };
    }
    seen.first = await read("08:12");
    asked.length = 0;
    all("#turns li")[2].click();
    await sleep(500);
    seen.asked = asked.slice();
    seen.second = await read("09:01");
    const item = one("#turns li");
    seen.wide = [item.scrollWidth, item.clientWidth];
    """

    def told(self, which, *keys):
        """The lines of a meeting. Before noon the hours are the same digits in every language that
        a browser can have, but for the mark that some put behind them."""
        return [tuple(re.sub(r"\s[AP]M\b", "", one[key]) if key == "text" else one[key]
                      for key in ("text", *keys)) for one in self.seen[which]["lines"]]

    def printed(self, number):
        """The lines without words of a meeting, as the server's own command prints them."""
        meeting = self.store.meetings("acme")[number]
        return transcribe.lines({**self.store.heard.transcript(meeting), "turns": []},
                                clock.by_zone("acme", "UTC"))

    def test_the_line_stands_between_the_turns_and_leads_nowhere(self):
        [lost] = self.printed(0)
        self.assertEqual(lost, f"08:10 to 08:15: {could_not(LOST)}")
        self.assertEqual(self.told("first", "button"), [
            ("08:05:20 them Good morning.", True), ("08:05:30 me Yes.", True), (lost, False),
            ("08:10:00 them Still here.", True), ("08:15:20 them Good morning.", True),
            ("08:15:30 me Yes.", True), ("08:20:00 them Still here.", True)])
        self.assertEqual((self.seen["first"]["heard"], self.seen["asked"]), ("", []))

    def test_a_moment_in_the_stretch_is_after_what_was_said_last(self):
        self.assertEqual([text for text, current in self.told("first", "current") if current],
                         ["08:10:00 them Still here."])

    def test_a_meeting_without_a_turn_shows_what_is_missing_and_not_that_nothing_was_said(self):
        """What the server gives as the reason is text and no markup."""
        self.assertEqual(self.printed(1), [f"09:05 to 09:07: {could_not(self.REASONS['09:05'])}"])
        self.assertEqual(self.seen["second"]["heard"], "")
        self.assertEqual(self.told("second", "button", "inside", "current"),
                         [(*self.printed(1), False, 0, False)])
        wide, room = self.seen["wide"]
        self.assertLessEqual(wide, room, "a long word of it is broken")


if __name__ == "__main__":
    unittest.main()
