"""Which chats a pass of the reader opens, as tables of cases."""

import unittest

from jobos.client.reader.plan import plan

LIMITS = {"reads": 5, "rotation": 3, "seconds": 40}

OPENED = {
    # (chats of waiting tasks, chats that changed): how many chats a pass opens as changed,
    # for a task and for the rotation, where six chats wait for the rotation and where none
    # does.
    (0, 0): ((0, 0, 3), (0, 0, 0)),
    (0, 1): ((1, 0, 3), (1, 0, 0)),
    (0, 3): ((3, 0, 2), (3, 0, 0)),
    (0, 6): ((4, 0, 1), (5, 0, 0)),
    (1, 0): ((0, 1, 3), (0, 1, 0)),
    (1, 1): ((1, 1, 3), (1, 1, 0)),
    (1, 3): ((3, 1, 1), (3, 1, 0)),
    (1, 6): ((3, 1, 1), (4, 1, 0)),
    (4, 0): ((0, 4, 1), (0, 4, 0)),
    (4, 1): ((1, 3, 1), (1, 4, 0)),
    (4, 3): ((3, 1, 1), (3, 2, 0)),
    (4, 6): ((3, 1, 1), (4, 1, 0)),
    (10, 0): ((0, 4, 1), (0, 5, 0)),
    (10, 1): ((1, 3, 1), (1, 4, 0)),
    (10, 3): ((3, 1, 1), (3, 2, 0)),
    (10, 6): ((3, 1, 1), (4, 1, 0)),
}


def listed(*ids, unread=(), sections=None):
    """The chat list in the order given. `sections` names the section of a chat that is not
    in `chats`."""
    return [{"id": cid, "title": cid.upper(), "section": (sections or {}).get(cid, "chats"),
             "index": index, "unread": cid in unread} for index, cid in enumerate(ids)]


def known(*ids, age=10, **more):
    """What the server holds of each chat, in list order, each read `age` seconds ago."""
    return {cid: {"index": index, "section": "chats", "unread": False, "age": age,
                  "last": "", **more} for index, cid in enumerate(ids)}


def picks(found):
    return [(pick["id"], pick["reason"]) for pick in found]


def busy(tasks, changes, turning=True):
    """A list, what is held of it, and its waiting tasks: three chats at the top that were
    read ten seconds ago, `tasks` chats of waiting tasks, six chats read long ago where
    `turning` (the higher its number, the longer ago), and `changes` chats that are new."""
    forced = [f"t{n}" for n in range(tasks)]
    old = [f"o{n}" for n in range(6)] if turning else []
    held = ["q0", "q1", "q2", *forced, *old]
    holds = known(*held)
    for n, cid in enumerate(old):
        holds[cid]["age"] = 400 + n
    return listed(*held, *(f"n{n}" for n in range(changes))), holds, forced


def counts(found):
    reasons = [pick["reason"] for pick in found]
    return reasons.count("new"), reasons.count("task"), reasons.count("rotation")


class Plan(unittest.TestCase):
    def check(self, cases):
        for name, rows, holds, force, limits, expected in cases:
            with self.subTest(name):
                self.assertEqual(picks(plan(rows, holds, force, limits)), expected)

    def test_a_chat_is_read_when_it_is_new_moved_up_or_turned_unread(self):
        self.check([
            ("a chat the server does not hold is new",
             listed(*"abcd"), known(*"abc"), [], LIMITS, [("d", "new")]),
            ("a list seen for the first time opens nothing as new",
             listed(*"abcdefgh"), {}, [], LIMITS,
             [("a", "top"), ("d", "rotation"), ("b", "top"), ("c", "top"), ("e", "rotation")]),
            ("a chat that moved up and one that turned unread, in the list's order",
             listed("c", "a", "b", unread=("b",)), known(*"abc", age=20), [], LIMITS,
             [("c", "moved"), ("b", "unread")]),
            ("a chat that moved down is left alone",
             listed("b", "c", "a"), known(*"abc", age=20), [], LIMITS,
             [("b", "moved"), ("c", "moved")]),
        ])

    def test_a_chat_that_stays_unread_is_read_again_after_290_seconds(self):
        def held(age):
            # The fourth chat, so that the rule for the top of the list does not apply to it.
            holds = known(*"abcd")
            holds["d"].update(unread=True, age=age)
            return holds

        rows = listed(*"abcd", unread=("d",))
        self.check([
            ("held as unread and read twenty seconds ago", rows, held(20), [], LIMITS, []),
            ("read exactly 290 seconds ago: it waits for the rotation",
             rows, held(290), [], LIMITS, [("d", "rotation")]),
            ("read longer ago than that", rows, held(291), [], LIMITS, [("d", "unread")]),
            ("seen unread and never read", rows, held(None), [], LIMITS, [("d", "unread")]),
            ("held as unread and drawn as read: nothing has changed",
             listed(*"abcd"), held(291), [], LIMITS, [("d", "rotation")]),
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
                                            "age": 20, "last": ""}},
             [], LIMITS, []),
            ("a chat higher up in a folder of the person's own did not move up",
             listed("a", "y", "x", sections=folder),
             {**known("a", "x", "y", age=20),
              "x": {"index": 1, "section": "custom-folder", "unread": False, "age": 20,
                    "last": ""},
              "y": {"index": 2, "section": "custom-folder", "unread": False, "age": 20,
                    "last": ""}},
             [], LIMITS, []),
        ])

    def test_the_first_chat_is_read_at_every_pass_and_the_next_two_at_every_third(self):
        def ages(first, second, third):
            holds = known(*"abcd")
            for cid, age in zip("abc", (first, second, third)):
                holds[cid]["age"] = age
            return holds

        folder = {"f": "custom-folder"}
        self.check([
            ("the first after more than fifty seconds",
             listed(*"abcd"), ages(51, 10, 10), [], LIMITS, [("a", "top")]),
            ("the first not at fifty",
             listed(*"abcd"), ages(50, 10, 10), [], LIMITS, []),
            ("the second and third after more than 170 seconds",
             listed(*"abcd"), ages(10, 171, 171), [], LIMITS, [("b", "top"), ("c", "top")]),
            ("the second and third not at 170 seconds: they wait for the rotation",
             listed(*"abcd"), ages(10, 170, 170), [], LIMITS,
             [("b", "rotation"), ("c", "rotation")]),
            ("the top of a list whose chats were never read",
             listed(*"abcd"), ages(None, None, None), [], LIMITS,
             [("a", "top"), ("b", "top"), ("c", "top")]),
            ("the fourth is not of the top: it waits for the rotation",
             listed(*"abcd"), {**ages(10, 10, 10), "d": {**known("d")["d"], "index": 3,
                                                         "age": 400}},
             [], LIMITS, [("d", "rotation")]),
            ("a folder of the person's own is not the top of the list",
             listed("f", "a", "b", "c", sections=folder),
             {**ages(51, 10, 10), "f": {"index": 0, "section": "custom-folder",
                                        "unread": False, "age": 10, "last": ""}},
             [], LIMITS, [("a", "top")]),
        ])

    def test_chats_of_waiting_tasks_are_read_in_the_order_they_are_given(self):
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

    def test_a_chat_of_a_waiting_task_that_has_changed_is_opened_once_as_changed(self):
        turned = known(*"abcd")
        self.check([
            ("turned unread", listed(*"abcd", unread=("d",)), turned, ["d"], LIMITS,
             [("d", "unread")]),
            ("new", listed(*"abcdx"), turned, ["x"], LIMITS, [("x", "new")]),
            ("the first of the list, read a minute ago",
             listed(*"abcd"), {**turned, "a": {**turned["a"], "age": 60}}, ["a", "d"], LIMITS,
             [("a", "top"), ("d", "task")]),
        ])

    def test_the_rotation_takes_the_chats_read_longest_ago(self):
        ids = [f"c{n}" for n in range(10)]
        holds = known(*ids)
        for n, cid in enumerate(ids):
            holds[cid]["age"] = 10 if n < 3 else n * 100
        barely = known(*"abcd")
        barely["c"]["age"] = 50
        barely["d"]["age"] = 51
        equals = known(*"abcvwxyz")
        for cid, age in zip("vwxyz", (None, 400, 400, None, 500)):
            equals[cid]["age"] = age
        one = {"reads": 5, "rotation": 1, "seconds": 40}
        self.check([
            ("up to three, the one read longest ago first",
             listed(*ids), holds, [], LIMITS,
             [("c9", "rotation"), ("c8", "rotation"), ("c7", "rotation")]),
            ("as many as the limits say",
             listed(*ids), holds, [], one, [("c9", "rotation")]),
            ("a chat never read comes before every chat that was",
             listed(*ids, "fresh"), {**holds, "fresh": {"index": 10, "section": "chats",
                                                        "unread": False, "age": None,
                                                        "last": ""}},
             [], one, [("fresh", "rotation")]),
            ("never read first, then by age, and the list's order among equals",
             listed(*"abcvwxyz"), equals, [], {"reads": 5, "rotation": 5, "seconds": 40},
             [("v", "rotation"), ("y", "rotation"), ("z", "rotation"), ("w", "rotation"),
              ("x", "rotation")]),
            ("only a chat read more than fifty seconds ago",
             listed(*"abcd"), barely, [], LIMITS, [("d", "rotation")]),
        ])

    def test_what_a_pass_of_five_reads_opens(self):
        for (tasks, changes), expected in OPENED.items():
            for turning, numbers in zip((True, False), expected):
                with self.subTest(tasks=tasks, changes=changes, turning=turning):
                    found = plan(*busy(tasks, changes, turning), LIMITS)
                    self.assertEqual(counts(found), numbers)
                    self.assertEqual(len(found), sum(numbers), "no other reason is picked")

    def test_the_picks_begin_with_the_first_of_each_kind(self):
        def ordered(tasks, changes, turning=True, reads=5):
            limits = {"reads": reads, "rotation": 3, "seconds": 40}
            return [pick["id"] for pick in plan(*busy(tasks, changes, turning), limits)]

        self.assertEqual(ordered(4, 3), ["n0", "o5", "t0", "n1", "n2"])
        self.assertEqual(ordered(2, 1, reads=6), ["n0", "o5", "t0", "t1", "o4", "o3"],
                         "then the rest of each: what changed, the tasks, the rotation")
        self.assertEqual(ordered(2, 2, reads=6), ["n0", "o5", "t0", "n1", "t1", "o4"])
        self.assertEqual(ordered(2, 0), ["o5", "t0", "t1", "o4", "o3"])
        self.assertEqual(ordered(2, 2, turning=False), ["n0", "t0", "n1", "t1"])
        self.assertEqual(ordered(0, 2), ["n0", "o5", "n1", "o4", "o3"])

    def test_never_more_picks_than_reads_and_no_chat_twice(self):
        expected = {-1: (0, 0, 0), 0: (0, 0, 0), 1: (0, 0, 1), 2: (0, 1, 1), 3: (1, 1, 1),
                    4: (2, 1, 1), 5: (3, 1, 1), 6: (4, 1, 1)}
        for reads, numbers in expected.items():
            with self.subTest(reads=reads):
                found = plan(*busy(10, 6), {"reads": reads, "rotation": 3, "seconds": 40})
                self.assertEqual(counts(found), numbers)
                self.assertLessEqual(len(found), max(0, reads))
                self.assertEqual(len({pick["id"] for pick in found}), len(found))
        self.check([
            ("two reads and three tasks",
             listed(*"abcd"), known(*"abcd"), ["a", "b", "c"],
             {"reads": 2, "rotation": 3, "seconds": 40}, [("a", "task"), ("b", "task")]),
        ])

    def test_a_rotation_of_none_or_less_takes_no_chat(self):
        for rotation in (0, -1):
            with self.subTest(rotation=rotation):
                limits = {"reads": 5, "rotation": rotation, "seconds": 40}
                self.assertEqual(counts(plan(*busy(0, 2), limits)), (2, 0, 0))
                self.assertEqual(counts(plan(*busy(0, 0), limits)), (0, 0, 0))
                # And no read is kept back for it: with more changes than reads, every
                # read goes to a change, or to a change and a waiting task's chat.
                self.assertEqual(counts(plan(*busy(0, 6), limits)), (5, 0, 0))
                self.assertEqual(counts(plan(*busy(2, 6), limits)), (4, 1, 0))

    def test_a_chat_the_list_shows_twice_is_opened_once(self):
        def twice(*ids):
            rows = listed(*ids)
            return rows + [{**rows[-1], "index": len(rows)}]

        held = known(*"abcd")
        self.check([
            ("as changed", twice(*"abcdx"), held, [], LIMITS, [("x", "new")]),
            ("for its task, though it was read long ago",
             twice(*"abcd"), {**held, "d": {**held["d"], "age": 400}}, ["d"], LIMITS,
             [("d", "task")]),
            ("in the rotation", twice(*"abcd"), {**held, "d": {**held["d"], "age": 400}}, [],
             LIMITS, [("d", "rotation")]),
        ])

    def test_each_pick_carries_the_last_message_the_server_holds(self):
        holds = known(*"abce")
        holds["b"]["last"] = "1798119990123"
        holds["e"].update(last="1798119990456", age=400)
        found = plan(listed(*"abcde"), holds, ["b"], LIMITS)
        self.assertEqual(found, [{"id": "d", "reason": "new", "last": ""},
                                 {"id": "e", "reason": "rotation", "last": "1798119990456"},
                                 {"id": "b", "reason": "task", "last": "1798119990123"}])

    def test_a_row_without_an_id_is_no_chat(self):
        rows = listed("a", "", "b")
        self.assertEqual(picks(plan(rows, known("a", "b", age=400), [""], LIMITS)),
                         [("a", "top"), ("b", "top")])

    def test_it_changes_nothing_it_is_given(self):
        rows, holds, force = listed(*"abcd"), known(*"abc", age=400), ["b"]
        before = repr((rows, holds, force, LIMITS))
        plan(rows, holds, force, LIMITS)
        self.assertEqual(repr((rows, holds, force, LIMITS)), before)


if __name__ == "__main__":
    unittest.main()
