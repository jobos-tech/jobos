"""Which chats a pass of the reader opens, as tables of cases."""

import unittest

from jobos.client.reader.plan import plan

NOW = 1798120000.0
LIMITS = {"reads": 5, "rotation": 3, "seconds": 40}


def listed(*ids, unread=(), sections=None):
    """The chat list in the order given. `sections` names the section of a chat that is not
    in `chats`."""
    return [{"id": cid, "title": cid.upper(), "section": (sections or {}).get(cid, "chats"),
             "index": index, "unread": cid in unread} for index, cid in enumerate(ids)]


def known(*ids, age=10, **more):
    """What the server holds of each chat, in list order, all read `age` seconds ago."""
    return {cid: {"index": index, "section": "chats", "unread": False, "read": NOW - age,
                  "last": "", **more} for index, cid in enumerate(ids)}


def picks(found):
    return [(pick["id"], pick["reason"]) for pick in found]


class Plan(unittest.TestCase):
    def check(self, cases):
        for name, rows, holds, force, limits, expected in cases:
            with self.subTest(name):
                self.assertEqual(picks(plan(rows, holds, force, NOW, limits)), expected)

    def test_chats_of_waiting_tasks_come_first_at_every_pass(self):
        fresh = known(*"abcdef")
        self.check([
            ("a task's chat is read though it was read ten seconds ago",
             listed(*"abcdef"), fresh, ["c"], LIMITS, [("c", "task")]),
            ("in the order the tasks are given",
             listed(*"abcdef"), fresh, ["e", "b"], LIMITS, [("e", "task"), ("b", "task")]),
            ("a task's chat that the list does not show is not opened",
             listed(*"abc"), known(*"abc"), ["z", "b"], LIMITS, [("b", "task")]),
            ("named twice, opened once",
             listed(*"abc"), known(*"abc"), ["b", "b"], LIMITS, [("b", "task")]),
        ])

    def test_a_chat_is_read_when_it_is_new_moved_up_or_turned_unread(self):
        self.check([
            ("a chat the server does not hold is new",
             listed(*"abcd"), known(*"abc"), [], LIMITS, [("d", "new")]),
            ("a list seen for the first time opens nothing as new",
             listed(*"abcdefgh"), {}, [], LIMITS,
             [("a", "top"), ("b", "top"), ("c", "top"), ("d", "rotation"), ("e", "rotation")]),
            ("a chat that moved up and one that turned unread",
             listed("c", "a", "b", unread=("b",)), known(*"abc", age=20), [], LIMITS,
             [("c", "moved"), ("b", "unread")]),
            ("a chat that moved down is left alone",
             listed("b", "c", "a"), known(*"abc", age=20), [], LIMITS,
             [("b", "moved"), ("c", "moved")]),
        ])

    def test_an_unread_chat_is_read_again_only_after_five_minutes(self):
        def held(age):
            # The fourth chat, so that the rule for the top of the list does not apply to it.
            holds = known(*"abcd")
            holds["d"].update(unread=True, read=NOW - age)
            return holds

        rows = listed(*"abcd", unread=("d",))
        self.check([
            ("held as unread and read twenty seconds ago", rows, held(20), [], LIMITS, []),
            ("read exactly five minutes ago: it waits for the rotation",
             rows, held(300), [], LIMITS, [("d", "rotation")]),
            ("read longer ago than that", rows, held(301), [], LIMITS, [("d", "unread")]),
        ])

    def test_moving_up_counts_within_one_section_and_not_in_the_persons_own_folders(self):
        folder = {"x": "custom-folder", "y": "custom-folder"}
        self.check([
            ("a chat that came into another section did not move up",
             listed("c", "a", "b", sections={"c": "meetings"}), known(*"abc", age=20), [],
             LIMITS, []),
            ("a chat whose place the server does not hold did not move up",
             listed("c", "a", "b"),
             {**known(*"ab", age=20), "c": {"index": None, "section": "chats", "unread": False,
                                            "read": NOW - 20, "last": ""}},
             [], LIMITS, []),
            ("a chat higher up in a folder of the person's own did not move up",
             listed("a", "y", "x", sections=folder),
             {**known("a", "x", "y", age=20),
              "x": {"index": 1, "section": "custom-folder", "unread": False, "read": NOW - 20,
                    "last": ""},
              "y": {"index": 2, "section": "custom-folder", "unread": False, "read": NOW - 20,
                    "last": ""}},
             [], LIMITS, []),
        ])

    def test_the_first_chat_is_read_every_minute_and_the_next_two_every_three(self):
        def ages(first, second, third):
            holds = known(*"abcd")
            for cid, age in zip("abc", (first, second, third)):
                holds[cid]["read"] = NOW - age
            return holds

        folder = {"f": "custom-folder"}
        self.check([
            ("the first after more than fifty seconds",
             listed(*"abcd"), ages(51, 10, 10), [], LIMITS, [("a", "top")]),
            ("the first not at fifty",
             listed(*"abcd"), ages(50, 10, 10), [], LIMITS, []),
            ("the second and third after more than three minutes",
             listed(*"abcd"), ages(10, 181, 181), [], LIMITS, [("b", "top"), ("c", "top")]),
            ("the second and third not at three minutes: they wait for the rotation",
             listed(*"abcd"), ages(10, 180, 180), [], LIMITS,
             [("b", "rotation"), ("c", "rotation")]),
            ("the fourth is not of the top",
             listed(*"abcd"), {**ages(10, 10, 10), "d": {**known("d")["d"], "index": 3,
                                                         "read": NOW - 55}},
             [], LIMITS, []),
            ("a folder of the person's own is not the top of the list",
             listed("f", "a", "b", "c", sections=folder),
             {**ages(51, 10, 10), "f": {"index": 0, "section": "custom-folder",
                                        "unread": False, "read": NOW - 55, "last": ""}},
             [], LIMITS, [("a", "top")]),
        ])

    def test_free_reads_go_to_the_chats_read_longest_ago(self):
        ids = [f"c{n}" for n in range(10)]
        holds = known(*ids)
        for n, cid in enumerate(ids):
            holds[cid]["read"] = NOW - (10 if n < 3 else n * 100)
        barely = known(*"abcd")
        barely["c"]["read"] = NOW - 60
        barely["d"]["read"] = NOW - 61
        self.check([
            ("up to three, the oldest read first",
             listed(*ids), holds, [], LIMITS,
             [("c9", "rotation"), ("c8", "rotation"), ("c7", "rotation")]),
            ("one is reserved when the other reasons fill the pass",
             listed(*ids), holds, ["c1", "c2", "c3", "c4", "c5"], LIMITS,
             [("c1", "task"), ("c2", "task"), ("c3", "task"), ("c4", "task"),
              ("c9", "rotation")]),
            ("as many as the limits say",
             listed(*ids), holds, [], {"reads": 5, "rotation": 1, "seconds": 40},
             [("c9", "rotation")]),
            ("never more reads than the limit",
             listed(*ids), holds, ["c1", "c2", "c3"], {"reads": 2, "rotation": 3, "seconds": 40},
             [("c1", "task"), ("c9", "rotation")]),
            ("never more reads than the limit where no chat waits for the rotation",
             listed(*"abcd"), known(*"abcd"), ["a", "b", "c"],
             {"reads": 2, "rotation": 3, "seconds": 40}, [("a", "task"), ("b", "task")]),
            ("a chat never read comes before every chat that was",
             listed(*ids, "fresh"), {**holds, "fresh": {"index": 10, "section": "chats",
                                                        "unread": False, "read": 0, "last": ""}},
             [], {"reads": 5, "rotation": 1, "seconds": 40}, [("fresh", "rotation")]),
            ("only a chat read more than a minute ago",
             listed(*"abcd"), barely, [], LIMITS, [("d", "rotation")]),
        ])

    def test_each_pick_carries_the_last_message_the_server_holds(self):
        holds = known(*"abce")
        holds["b"]["last"] = "1798119990123"
        holds["e"].update(last="1798119990456", read=NOW - 400)
        found = plan(listed(*"abcde"), holds, ["b"], NOW, LIMITS)
        self.assertEqual(found, [{"id": "b", "reason": "task", "last": "1798119990123"},
                                 {"id": "d", "reason": "new", "last": ""},
                                 {"id": "e", "reason": "rotation", "last": "1798119990456"}])

    def test_a_row_without_an_id_is_no_chat(self):
        rows = listed("a", "", "b")
        self.assertEqual(picks(plan(rows, known("a", "b", age=400), [""], NOW, LIMITS)),
                         [("a", "top"), ("b", "top")])

    def test_it_changes_nothing_it_is_given(self):
        rows, holds, force = listed(*"abcd"), known(*"abc", age=400), ["b"]
        before = repr((rows, holds, force, LIMITS))
        plan(rows, holds, force, NOW, LIMITS)
        self.assertEqual(repr((rows, holds, force, LIMITS)), before)


if __name__ == "__main__":
    unittest.main()
