"""The words and the buttons of a part of the bot, as Telegram takes them."""

import unittest

from jobos.server.bot import feature
from jobos.server.bot.feature import MENU, Bold, Button, Exact, Feature, Person, Screen


def everybody(part: str, data: str) -> bool:
    return True


def written(*parts, rows=(), keys=None, may=everybody):
    return feature.written(Screen(parts, rows, keys), "mem", may)


def marked(message: dict) -> list[tuple[str, str]]:
    """The marks of a message as Telegram reads them: in UTF-16."""
    units = message["text"].encode("utf-16-le")
    return [(mark["type"],
             units[2 * mark["offset"]:2 * (mark["offset"] + mark["length"])].decode("utf-16-le"))
            for mark in message["entities"]]


class Roles(unittest.TestCase):
    def test_each_role_has_what_the_ones_below_it_have(self):
        self.assertEqual(
            {role: [least for least in feature.ROLES if feature.reaches(role, least)]
             for role in feature.ROLES},
            {"maintenance": ["maintenance"],
             "subscriber": ["maintenance", "subscriber"],
             "admin": ["maintenance", "subscriber", "admin"],
             "owner": ["maintenance", "subscriber", "admin", "owner"]})

    def test_no_role_and_one_of_another_jobos_reach_nothing(self):
        for role in (None, "", "guest"):
            self.assertFalse(feature.reaches(role, "maintenance"), role)

    def test_every_role_has_a_name_for_a_person(self):
        self.assertEqual(set(feature.TITLES), set(feature.ROLES))

    def test_a_person_may_what_their_role_may(self):
        reader = Person(7, "Maria", "subscriber")
        self.assertTrue(reader.may("subscriber"))
        self.assertFalse(reader.may("admin"))


class Words(unittest.TestCase):
    def test_a_text_stays_what_it_is(self):
        text = "*not bold* _nor this_ <b>nor</b> `this` [x](y) & 1 < 2"
        self.assertEqual(written(text), [{"text": text, "entities": []}])

    def test_marks_are_counted_as_telegram_counts(self):
        [message] = written("\U0001f600 at ", Bold("08:02"), ", say ", Exact("a \U0001f44d *b*"))
        self.assertEqual(message["text"], "\U0001f600 at 08:02, say a \U0001f44d *b*")
        self.assertEqual(marked(message), [("bold", "08:02"), ("code", "a \U0001f44d *b*")])

    def test_what_is_copied_with_several_lines_is_a_block(self):
        [message] = written("Reply:\n", Exact("Dear Tom,\nit is done."))
        self.assertEqual(marked(message), [("pre", "Dear Tom,\nit is done.")])

    def test_the_ends_are_trimmed_and_the_marks_with_them(self):
        [message] = written("\n ", Bold(" Today\n"), "\n")
        self.assertEqual((message["text"], marked(message)), ("Today", [("bold", "Today")]))

    def test_a_mark_of_which_nothing_is_left_is_none(self):
        self.assertEqual(written("Hello", Bold("\n")), [{"text": "Hello", "entities": []}])

    def test_a_message_without_words_is_none(self):
        for parts in ((), ("",), (" \n", Bold(" "))):
            with self.assertRaisesRegex(ValueError, "has words"):
                written(*parts)


class Long(unittest.TestCase):
    def test_one_that_fits_is_one(self):
        for text in ("a" * 4096, "\U0001f600" * 2048):
            [message] = written(text)
            self.assertEqual(message["text"], text)

    def test_no_message_is_longer_than_telegram_takes(self):
        for text in ("a" * 9000, "\U0001f600" * 5000, "ab\U0001f600" * 3000):
            pieces = [message["text"] for message in written(text)]
            self.assertEqual("".join(pieces), text)
            self.assertLessEqual(max(map(feature.size, pieces)), 4096)
            self.assertLessEqual(len(pieces), feature.size(text) // 4096 + 1)

    def test_it_is_cut_between_lines(self):
        lines = [f"{number}: " + "x" * 90 for number in range(100)]
        pieces = [message["text"] for message in written("\n".join(lines))]
        self.assertEqual("\n".join(pieces).split("\n"), lines)

    def test_a_line_that_is_too_long_is_cut_between_words(self):
        text = "Heading\n" + " ".join(["word"] * 2000)
        pieces = [message["text"] for message in written(text)]
        self.assertEqual(" ".join(pieces), text)
        self.assertGreater(len(pieces[0]), 4000)

    def test_a_text_begins_in_the_message_that_has_room_and_a_word_in_the_next(self):
        first, second = written("Heading\n", "word " * 819)
        self.assertGreater(len(first["text"]), 4000)
        self.assertEqual(f'{first["text"]} {second["text"]}', "Heading\n" + "word " * 818 + "word")
        first, second = written("a " * 2000, "b" * 500)
        self.assertEqual(second["text"], "b" * 500)

    def test_what_is_copied_is_not_cut_where_it_fits_into_a_message(self):
        reply = Exact("\n".join(["a line of the reply"] * 150))
        first, second = written("x\n" * 1000, reply)
        self.assertEqual(marked(second), [("pre", str(reply))])
        self.assertEqual(first["entities"], [])

    def test_a_mark_that_is_cut_goes_on(self):
        messages = written(Bold("b " * 3000))
        self.assertEqual([marked(message) for message in messages],
                         [[("bold", message["text"])] for message in messages])
        self.assertEqual(len(messages), 2)
        first, second = written("a " * 2000, Bold("b " * 500))
        self.assertGreater(len(first["text"]), 4000)

    def test_a_line_of_several_texts_is_not_cut_either(self):
        lines = [f"{number}: " + "\U0001f600 word " * 6 + "end" for number in range(300)]
        messages = written(*(part for line in lines for part in (
            Bold(line.partition(" ")[0]), " " + line.partition(" ")[2] + "\n")))
        self.assertGreater(len(messages), 3)
        self.assertEqual("\n".join(message["text"] for message in messages).split("\n"), lines)
        self.assertEqual([mark for message in messages for mark in marked(message)],
                         [("bold", f"{number}:") for number in range(300)])

    def test_no_message_has_more_marks_than_telegram_shows(self):
        messages = written(*(part for number in range(250) for part in (Bold(number), "\n")))
        self.assertEqual([len(message["entities"]) for message in messages], [100, 100, 50])
        self.assertEqual([mark for message in messages for mark in marked(message)],
                         [("bold", str(number)) for number in range(250)])
        self.assertEqual([len(message["entities"])
                          for message in written(*([Bold("a"), Exact("b")] * 75))], [100, 50])

    def test_the_buttons_stand_under_the_last_one(self):
        first, second = written("a" * 5000, rows=((MENU,),))
        self.assertNotIn("reply_markup", first)
        self.assertIn("reply_markup", second)


class Buttons(unittest.TestCase):
    def rows(self, *rows, may=everybody):
        [message] = written("Hello", rows=rows, may=may)
        return message.get("reply_markup", {}).get("inline_keyboard")

    def test_each_kind(self):
        self.assertEqual(
            self.rows((Button("Past 24h", "past"), Button("Memory")),
                      (Button("Copy", copy="It is done."), Button("Open", url="https://a.example")),
                      (Button("Meeting chat", "open", of="live"), MENU)),
            [[{"text": "Past 24h", "callback_data": "mem:past"},
              {"text": "Memory", "callback_data": "mem:"}],
             [{"text": "Copy", "copy_text": {"text": "It is done."}},
              {"text": "Open", "url": "https://a.example"}],
             [{"text": "Meeting chat", "callback_data": "live:open"},
              {"text": "Menu", "callback_data": "home:"}]])

    def test_one_that_the_person_may_not_press_is_not_shown(self):
        asked = []

        def may(part, data):
            asked.append((part, data))
            return data == "past"

        self.assertEqual(
            self.rows((Button("Done", "done"),), (Button("Past 24h", "past"), Button("No", "no")),
                      (Button("Copy", copy="x"), Button("Chat", "open", of="live")), may=may),
            [[{"text": "Past 24h", "callback_data": "mem:past"}],
             [{"text": "Copy", "copy_text": {"text": "x"}}]])
        self.assertEqual(asked, [("mem", "done"), ("mem", "past"), ("mem", "no"), ("live", "open")])

    def test_no_row_is_left_empty(self):
        self.assertIsNone(self.rows((Button("Done", "done"),), may=lambda part, data: False))

    def test_the_data_has_64_bytes_with_the_name_of_the_part(self):
        self.assertEqual(self.rows((Button("x", "é" * 30),)),
                         [[{"text": "x", "callback_data": "mem:" + "é" * 30}]])
        with self.assertRaisesRegex(ValueError, "65 bytes .* 64 are the most"):
            self.rows((Button("x", "é" * 30 + "a"),))

    def test_a_press_copies_256_characters(self):
        for text in ("a" * 256, "\U0001f600" * 256):
            self.assertEqual(self.rows((Button("x", copy=text),)),
                             [[{"text": "x", "copy_text": {"text": text}}]])
        for text in ("a" * 257, "\U0001f600" * 257):
            with self.assertRaisesRegex(ValueError, "256 are the most"):
                self.rows((Button("x", copy=text),))

    def test_a_page_that_telegram_does_not_open_has_none(self):
        for url in ("http://localhost:8765/", "https://example/", "https://user@example.com/",
                    "https://[2001:db8::1]/", "https://[::ffff:192.0.2.7]/", "https://[",
                    "https://a.example:99999/", "https://", "zoommtg://a.example/join?a=1",
                    "msteams:/l/meetup-join/1", "mailto:user@example.com", "tel:123", "a.example"):
            with self.subTest(url):
                self.assertEqual(self.rows((Button("Open", url=url), MENU)),
                                 [[{"text": "Menu", "callback_data": "home:"}]])

    def test_an_address_is_written_as_telegram_takes_it(self):
        for url, there in (
                ('https://a.example/\u00e9?b="<c>"', "https://a.example/\u00e9?b=%22%3Cc%3E%22"),
                ("http://192.0.2.7:8765/a?b=%20&c#d", "http://192.0.2.7:8765/a?b=%20&c#d")):
            self.assertEqual(self.rows((Button("Open", url=url),)),
                             [[{"text": "Open", "url": there}]])

    def test_a_message_has_100_at_the_most(self):
        rows = [(Button("Yes", f"yes{number}"), Button("No", f"no{number}"))
                for number in range(51)]
        self.assertEqual(len(self.rows(*rows[:50])), 50)
        self.assertEqual(len(self.rows(*rows, may=lambda part, data: data != "no0" and
                                       data != "yes0")), 50)
        with self.assertRaisesRegex(ValueError, "100 buttons at the most, not 102"):
            self.rows(*rows)

    def test_one_that_would_do_two_things_or_has_no_words_is_refused(self):
        for button in (Button("x", "a", copy="b"), Button("x", copy="b", url="https://a.example"),
                       Button("x", of="live", url="https://a.example"), Button("", "a")):
            with self.assertRaises(ValueError):
                self.rows((button,))


class Keys(unittest.TestCase):
    def test_they_are_shown_and_taken_away(self):
        [shown] = written("Open", keys=(("Suggest reply", "Brief"), ("End",)))
        self.assertEqual(shown["reply_markup"], {
            "keyboard": [[{"text": "Suggest reply"}, {"text": "Brief"}], [{"text": "End"}]],
            "resize_keyboard": True, "is_persistent": True})
        [gone] = written("Closed", keys=())
        self.assertEqual(gone["reply_markup"], {"remove_keyboard": True})
        [neither] = written("Hello")
        self.assertNotIn("reply_markup", neither)

    def test_a_message_has_no_keys_beside_its_buttons(self):
        for keys in ((), (("End",),)):
            with self.assertRaisesRegex(ValueError, "not both"):
                written("Hello", rows=((MENU,),), keys=keys)


class Parts(unittest.TestCase):
    def test_a_part_that_says_no_more_takes_its_least_role_for_every_button(self):
        class Part(Feature):
            name, least = "part", "admin"

        self.assertEqual(Part().needs("anything"), "admin")
        self.assertEqual((Part().there("acme"), Part().settings("acme")), ("", ()))
        self.assertIsNone(Part().desk("acme"))

    def test_the_name_of_a_part_leaves_its_data_room(self):
        self.assertEqual(feature.named("mem"), "mem")
        for name in ("", "Mem", "me:m", "me m", "memories9", "memoryofall"):
            with self.assertRaises(ValueError):
                feature.named(name)


if __name__ == "__main__":
    unittest.main()
