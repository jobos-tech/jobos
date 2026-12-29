"""The files that a public repository has for its readers: how to report a weakness, how to report
a fault or offer a change, and the forms for an issue.

They are prose for strangers, so what is held here is what would mislead one: a link that leads
nowhere, an address that takes no private report, and a promise that nobody made.
"""

import re
import unittest
from pathlib import Path

from tests.test_agent_install import headings
from tests.test_readme import README, fenced

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = re.search(r"^git clone (https://\S+)$", README, re.MULTILINE)[1]
PRIVATE_FORM = f"{REPOSITORY}/security/advisories/new"
PAGES = ("SECURITY.md", "CONTRIBUTING.md")
FORMS = ("fault.yml", "question.yml")

# A length of time, as somebody would name one who promises an answer.
TIME = re.compile(r"(?i)\b(?:\d+|one|two|three|a few|an?) (?:working |business )?"
                  r"(?:hours?|days?|weeks?|months?)\b")

CREDIT = "How would you like to be credited?"
# What each form says of it: a commit names the person, and no file does.
CREDITED = {"fault.yml": "The commit that repairs the fault names you as you say here.",
            "question.yml": "A commit that comes of this names you as you say here."}

# What the code host takes of a form, as its documentation has it: the keys of the form itself, and
# those of the attributes of a field, by the types of field that the forms here use.
OWN_KEYS = {"name", "description", "title", "labels", "assignees", "projects", "type", "body"}
ATTRIBUTES = {"markdown": {"value"},
              "input": {"label", "description", "placeholder", "value"},
              "textarea": {"label", "description", "placeholder", "value", "render"}}


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def form(name):
    """A form for issues, read by its lines, because JobOS has no reader for YAML: its own keys,
    and its fields in their order. A line that has not the shape of these forms is an error."""
    own, fields, part = {}, [], None
    for line in read(f".github/ISSUE_TEMPLATE/{name}").splitlines():
        if not line or line.startswith(" " * 8):
            continue                    # of a text that goes on over several lines
        key = re.fullmatch(r"( {0}| {4}| {6}|  - )([a-z_]+):(?: (\S.*))?", line)
        if key is None:
            raise AssertionError(f"{name}: {line!r} has not the shape of these forms")
        depth, word, value = key.groups()
        if depth == "":
            own[word] = value
        elif depth == "  - ":
            fields.append({word: value})
        elif depth == " " * 4:
            part = word
            fields[-1][part] = {} if value is None else value
        else:
            fields[-1][part][word] = value
    return own, fields


class Pages(unittest.TestCase):
    def test_every_link_leads_to_a_file_or_a_heading_or_to_the_repository(self):
        for name in PAGES:
            text = read(name)
            links = re.findall(r"\]\(([^)]+)\)", text) + re.findall(r"<(https?:[^>]+)>", text)
            self.assertTrue(links, name)
            for link in links:
                with self.subTest(page=name, link=link):
                    if link.startswith("http"):
                        self.assertTrue(link.startswith(f"{REPOSITORY}/"))
                        continue
                    path, _, heading = link.partition("#")
                    self.assertTrue((ROOT / path).is_file())
                    if heading:
                        self.assertIn(heading, headings(read(path)))

    def test_none_names_a_mailbox_or_a_time_for_an_answer(self):
        for name in PAGES:
            text = " ".join(read(name).split())
            with self.subTest(page=name):
                self.assertNotRegex(text, r"\S@\S|mailto:")
                self.assertNotRegex(text, TIME)

    def test_no_line_is_longer_than_a_hundred_characters(self):
        for name in PAGES:
            with self.subTest(page=name):
                self.assertEqual([line for line in read(name).splitlines() if len(line) > 100], [])


class Security(unittest.TestCase):
    def test_a_weakness_goes_to_the_private_form_and_not_into_an_issue(self):
        """The form stands before anything else that the page links to, and by its address."""
        text = read("SECURITY.md")
        self.assertIn("not as an issue", " ".join(text.split()))
        self.assertEqual(re.findall(r"https?://[^\s<>)]+", text)[0], PRIVATE_FORM)

    def test_what_is_known_is_said_and_needs_no_report(self):
        known = " ".join(read("SECURITY.md").split("\n## What is known\n")[1].split())
        self.assertIn("is not encrypted yet", known)
        self.assertIn("needs no report", known)
        self.assertIn(f"]({REPOSITORY}/issues/1)", known, "the issue itself, and not the list")


class Contributing(unittest.TestCase):
    def test_the_command_for_the_tests_is_the_one_that_the_workflow_runs(self):
        """Without `-v`, which has the log of the workflow name every test, and without the
        modules of the part that a job runs."""
        runs = re.findall(r"^ *(?:- )?run: python (-.*unittest.*?)(?: \$\(.*)?$",
                          read(".github/workflows/tests.yml"), re.MULTILINE)
        self.assertTrue(runs)
        self.assertEqual({f"python3 {words.removesuffix(' -v')}" for words in runs},
                         {line.strip() for line in fenced(read("CONTRIBUTING.md"))[0]})

    def test_credit_is_given_in_a_commit_message_and_no_file_is_kept_for_it(self):
        text = " ".join(read("CONTRIBUTING.md").split())
        for rule in ("Credit is given in commit messages, and no file of the repository names a "
                     "person.",
                     "ends with a line `Reported-by:` and the name of whoever reported it",
                     "ends with a line `Co-authored-by:` and that person's name",
                     "by a name, by a handle or not at all",
                     "Nobody is named who has not said how."):
            with self.subTest(rule=rule):
                self.assertIn(rule, text)
        kept = re.compile(r"(?i)(thanks|authors|contributors|credits|maintainers)\b")
        self.assertEqual(sorted(path.name for path in ROOT.iterdir() if kept.match(path.name)), [])


class Forms(unittest.TestCase):
    """Only the code host reads the forms, from the main branch, so a mistake in one would first
    show there."""

    def test_each_has_the_shape_that_the_code_host_takes(self):
        names = set()
        for name in FORMS:
            own, fields = form(name)
            with self.subTest(form=name):
                self.assertLessEqual({"name", "description", "body"}, set(own))
                self.assertLessEqual(set(own), OWN_KEYS)
                self.assertGreater(len(own["name"]), 3)
                names.add(own["name"])
                asked = [field for field in fields if field["type"] != "markdown"]
                self.assertTrue(asked)
                for key in ("id", "label"):
                    found = [field["id"] if key == "id" else field["attributes"]["label"].lower()
                             for field in asked]
                    self.assertEqual(len(found), len(set(found)), found)
            for field in fields:
                with self.subTest(form=name, field=field.get("id")):
                    self.assertIn(field["type"], ATTRIBUTES)
                    self.assertLessEqual(set(field), {"type", "id", "attributes", "validations"})
                    self.assertLessEqual(set(field["attributes"]), ATTRIBUTES[field["type"]])
                    self.assertIn(field.get("validations"), (None, {"required": "true"}))
                    if field["type"] == "markdown":
                        self.assertNotIn("id", field)
                        self.assertIn("value", field["attributes"])
                    else:
                        self.assertRegex(field["id"], r"\A[A-Za-z0-9_-]+\Z")
                        # Words of this kind are refused in a label, whatever is asked for.
                        self.assertNotRegex(field["attributes"]["label"],
                                            r"(?i)password|token|secret|credential")
        self.assertEqual(len(names), len(FORMS), "each form has a name of its own")

    def test_no_value_on_a_line_needs_quotes(self):
        """A colon with a blank behind it, a number sign after one, or a mark of YAML at the
        beginning gives a value another meaning than its text."""
        for name in (*FORMS, "config.yml"):
            for line in read(f".github/ISSUE_TEMPLATE/{name}").splitlines():
                value = re.fullmatch(r"(?: {0,6}|  - )[a-z_]+: (\S.*)", line)
                if value and value[1] not in ("|", ">-"):
                    with self.subTest(form=name, line=line):
                        self.assertNotRegex(value[1], r"""\A[][{}>|*&!%@`"'#,?:-]|: | #|:\Z""")
                self.assertLessEqual(len(line), 100, line)
                self.assertNotIn("\t", line)

    def test_each_asks_for_what_helps_and_leaves_the_credit_to_the_person(self):
        for name in FORMS:
            fields = {field.get("id"): field for field in form(name)[1]}
            with self.subTest(form=name):
                self.assertLessEqual({"system", "version", "command", "credit"}, set(fields))
                self.assertIn("`jobos --version`", fields["version"]["attributes"]["description"])
                self.assertEqual(fields["credit"]["attributes"]["label"], CREDIT)
                self.assertNotIn("validations", fields["credit"])
                self.assertIn(f"By a name, by a handle, or not at all. {CREDITED[name]} This may "
                              "stay empty, and then nobody is named.",
                              " ".join(read(f".github/ISSUE_TEMPLATE/{name}").split()))
        needed = {field.get("id") for field in form("fault.yml")[1] if "validations" in field}
        self.assertLessEqual({"system", "version", "command"}, needed)

    def test_each_begins_with_what_never_belongs_in_an_issue(self):
        """In the words of CONTRIBUTING.md."""
        never = re.search(r"Everybody can read an issue\. [^.]+\.",
                          " ".join(read("CONTRIBUTING.md").split()))[0]
        for word in ("a recording", "a picture of a screen", "a transcript", "a token",
                     "a pairing code", "anything of an employer's"):
            self.assertIn(word, never)
        for name in FORMS:
            with self.subTest(form=name):
                self.assertEqual(form(name)[1][0]["type"], "markdown")
                text = " ".join(read(f".github/ISSUE_TEMPLATE/{name}").split())
                self.assertIn(f"value: | {never}", text)

    def test_the_chooser_names_the_private_form_and_offers_no_issue_without_a_form(self):
        lines = read(".github/ISSUE_TEMPLATE/config.yml").splitlines()
        self.assertEqual([re.match(r" *(?:- )?([a-z_]+):", line)[1] for line in lines
                          if not line.startswith(" " * 6)],
                         ["blank_issues_enabled", "contact_links", "name", "url", "about"])
        self.assertIn("blank_issues_enabled: false", lines)
        self.assertIn(f"    url: {PRIVATE_FORM}", lines)


if __name__ == "__main__":
    unittest.main()
