"""One entry of a JSON file that belongs to another program: put in, replaced and taken out, with
every other byte as it was."""

import itertools
import json
import unittest

from jobos import jsontext

ENTRY = {"command": "/opt/jobos/bin/python", "args": ["-P", "mcp", "acme"]}

LAID_OUT = """{
  "globalShortcut": "",
  "mcpServers": {
    "files": {
      "command": "npx",
      "args": ["-y", "a-server"]
    }
  },
  "scale": 1.50
}
"""


def put(text, entry=ENTRY, name="jobos-acme"):
    return jsontext.put(text, "mcpServers", name, entry)


def drop(text, name="jobos-acme"):
    return jsontext.drop(text, "mcpServers", name)


class Put(unittest.TestCase):
    def test_an_entry_goes_behind_the_others_as_the_file_is_laid_out(self):
        self.assertEqual(put(LAID_OUT), """{
  "globalShortcut": "",
  "mcpServers": {
    "files": {
      "command": "npx",
      "args": ["-y", "a-server"]
    },
    "jobos-acme": {
      "command": "/opt/jobos/bin/python",
      "args": [
        "-P",
        "mcp",
        "acme"
      ]
    }
  },
  "scale": 1.50
}
""")

    def test_a_file_that_has_no_entries_yet_gets_the_object_for_them(self):
        self.assertEqual(put('{\n    "theme": "dark"\n}\n', {"command": "a"}), """{
    "theme": "dark",
    "mcpServers": {
        "jobos-acme": {
            "command": "a"
        }
    }
}
""")

    def test_an_empty_object_is_filled_in_its_place(self):
        self.assertEqual(put('{\n\t"mcpServers": {},\n\t"a": 1\n}', {"command": "a"}),
                         '{\n\t"mcpServers": {\n\t\t"jobos-acme": {\n\t\t\t"command": "a"\n\t\t}'
                         '\n\t},\n\t"a": 1\n}')

    def test_nothing_and_an_empty_object_become_a_whole_file(self):
        whole = ('{\n  "mcpServers": {\n    "jobos-acme": {\n      "command": "a"\n    }\n  }\n}')
        for text, end in (("", "\n"), (" \n", "\n"), ("{}", ""), ("{}\n", "\n"), ("{ }\n", "\n"),
                          ("{\n}\n", "\n")):
            with self.subTest(text=text):
                self.assertEqual(put(text, {"command": "a"}), whole + end)

    def test_a_file_on_one_line_stays_on_one(self):
        self.assertEqual(put('{"mcpServers": {"b": {"command": "x"}}, "a": 1}', {"command": "a"}),
                         '{"mcpServers": {"b": {"command": "x"}, "jobos-acme": {"command": "a"}}, '
                         '"a": 1}')
        self.assertEqual(put('{"a":1}', {"command": "a"}),
                         '{"a":1,"mcpServers": {"jobos-acme": {"command": "a"}}}')
        self.assertEqual(put('{"mcpServers": {}, "a": 1}\n', {"command": "a"}),
                         '{"mcpServers": {"jobos-acme": {"command": "a"}}, "a": 1}\n')

    def test_an_entry_of_that_name_is_replaced_where_it_stands(self):
        text = put(put(LAID_OUT, {"command": "old"}), {"command": "last"}, "last")
        self.assertEqual(put(text, {"command": "new"}), text.replace('"old"', '"new"'))

    def test_the_ends_of_the_lines_stay_as_the_file_has_them(self):
        text = LAID_OUT.replace("\n", "\r\n")
        self.assertEqual(put(text), put(LAID_OUT).replace("\n", "\r\n"))
        self.assertEqual(drop(put(text)), text)
        for text in ("{}\n", '{\n  "mcpServers": {}\n}\n'):
            with self.subTest(text=text):
                self.assertEqual(put(text.replace("\n", "\r\n")),
                                 put(text).replace("\n", "\r\n"))

    def test_a_name_that_stands_deeper_in_the_file_is_not_taken_for_it(self):
        text = ('{\n  "projects": {"mcpServers": {"jobos-acme": 1}},\n  "text": "\\"mcpServers\\": '
                '{}"\n}')
        done = put(text)
        self.assertTrue(done.startswith(text[:-2]))
        self.assertEqual(json.loads(done)["projects"], {"mcpServers": {"jobos-acme": 1}})
        self.assertEqual(json.loads(done)["mcpServers"], {"jobos-acme": ENTRY})

    def test_letters_of_every_language_are_written_as_they_are(self):
        self.assertIn('"/home/you/Büro/🐍"', put("{}", {"command": "/home/you/Büro/🐍"}))


class Drop(unittest.TestCase):
    def test_what_was_put_in_is_taken_out_without_a_trace(self):
        for text in (LAID_OUT, '{"mcpServers": {"b": 1}, "a": 1}', '{"mcpServers":{"b":1}}',
                     '{\n\t"mcpServers": {},\n\t"a": 1\n}'):
            with self.subTest(text=text):
                self.assertEqual(drop(put(text)), text)

    def test_the_first_and_one_in_the_middle_go_as_well(self):
        text = '{\n  "mcpServers": {\n    "a": 1,\n    "b": {"x": "}"},\n    "c": 3\n  }\n}\n'
        for name, left in (("a", '    "b": {"x": "}"},\n    "c": 3\n'),
                           ("b", '    "a": 1,\n    "c": 3\n'),
                           ("c", '    "a": 1,\n    "b": {"x": "}"}\n')):
            with self.subTest(name=name):
                self.assertEqual(drop(text, name), '{\n  "mcpServers": {\n' + left + "  }\n}\n")

    def test_where_it_is_not_there_nothing_changes(self):
        for text in (LAID_OUT, "{}", "", '{"mcpServers": {}}', '{"a": 1}'):
            with self.subTest(text=text):
                self.assertEqual(drop(text), text)


class Both(unittest.TestCase):
    def test_in_every_layout_the_rest_is_the_same_and_keeps_its_order(self):
        """Every way in which a program lays such a file out, with one, two or no other entries
        and with members before and behind them."""
        others = ({}, {"b": {"command": "x", "args": []}}, {"b": [1, {"c": "]}"}], "é\"": None})
        ways = (dict(indent=2), dict(indent=4), dict(indent="\t"), dict(), dict(indent=0),
                dict(separators=(",", ":")), dict(indent=2, separators=(",", ": ")))
        for other, how, before, behind in itertools.product(
                others, ways, ({}, {"a": 1.0}), ({}, {"z": "{"})):
            value = before | {"mcpServers": other} | behind
            text = json.dumps(value, **how)
            with self.subTest(text=text):
                done = put(text)
                self.assertEqual(list(json.loads(done).items()),
                                 list((before | {"mcpServers": other | {"jobos-acme": ENTRY}}
                                       | behind).items()))
                self.assertEqual(drop(done), text)


class Unexpected(unittest.TestCase):
    """What is not what it should be is not changed, and the error says what it is instead."""

    CASES = (
        ('{"a": 1', "it is not JSON (line 1, column 8)"),
        ('{\n  // a comment\n  "a": 1\n}', "it is not JSON (line 2, column 3)"),
        ('{"a": 1,}', "it is not JSON (line 1, column 8)"),
        ("[]", "it does not hold an object"),
        ("null", "it does not hold an object"),
        ('{"mcpServers": []}', "`mcpServers` in it is not an object"),
        ('{"mcpServers": null}', "`mcpServers` in it is not an object"),
        ('{"mcpServers": {}, "a": 1, "mcpServers": {}}', "it has `mcpServers` twice"),
        ('{"mcpServers": {"jobos-acme": 1, "jobos-acme": 2}}', "it has `jobos-acme` twice"),
        ('{"a": ' + "[" * 200_000, "it is nested too deeply"),
    )

    def test_it_is_refused_with_the_reason(self):
        for text, why in self.CASES:
            for act in (put, drop):
                with self.subTest(text=text[:40], act=act.__name__):
                    with self.assertRaises(jsontext.Unexpected) as refused:
                        act(text)
                    self.assertEqual(str(refused.exception).split(" (line")[0],
                                     why.split(" (line")[0])

    def test_the_place_of_a_fault_is_named(self):
        for text, line in (('{"a": 1', 1), ('{\n  // a comment\n  "a": 1\n}', 2)):
            with self.subTest(text=text), self.assertRaisesRegex(
                    jsontext.Unexpected, rf"it is not JSON \(line {line}, column \d+\)"):
                put(text)

    def test_what_is_in_a_file_can_be_asked_for(self):
        self.assertEqual(jsontext.members(put(LAID_OUT), "mcpServers"),
                         json.loads(LAID_OUT)["mcpServers"] | {"jobos-acme": ENTRY})
        for text in ("", "{}", '{"a": 1}'):
            self.assertEqual(jsontext.members(text, "mcpServers"), {})
        for text, _ in self.CASES[:7]:
            with self.subTest(text=text), self.assertRaises(jsontext.Unexpected):
                jsontext.members(text, "mcpServers")


if __name__ == "__main__":
    unittest.main()
