"""The picture of the screen in what `jobos mcp JOB` answers: an agent that cannot open a file
of this computer is given the picture itself, beside the text of the tool."""

import base64
import json
import unittest
from pathlib import Path

from tests import test_hermes_plugin as plugin
from tests.test_mcp_frame import Case
from tests.test_mcp_tools import Served

FILES = '''
import json, sys
from jobos import cli, hermes_plugin
from jobos.hermes_plugin import schemas, tools

def there(settings, args):
    return json.dumps({"path": cli.__file__, "note": "A file."})

def screen(settings, args):
    if args.get("at") == "gone":
        return json.dumps({"path": cli.__file__ + ".gone", "note": "A file."})
    return json.dumps({"path": cli.__file__})

further = {"name": "jobos_file", "description": "A tool that is still to come.",
           "parameters": {"type": "object", "properties": {}, "required": []}}
hermes_plugin.TOOLS = ((further, there), (schemas.SCREEN, screen))
sys.exit(cli.main())
'''
"""The program, with a tool in the plugin that names a file which is no picture, and with a
screen whose file is gone by the time it is read, or whose answer lacks the note."""

NOTE = ("A JPEG picture, in this result and in the file. Where small text cannot be read, ask "
        "again with a larger `width`, such as 1920 or 2560, or look at a part of the file.")
"""What the result says of its picture. The plugin's note asks the agent to look at the file, and a
model that had the picture in the result as well looked at it twice."""


def size(picture):
    """The width and the height that a JPEG says it has."""
    at = 2
    while not (0xC0 <= picture[at + 1] <= 0xCF and picture[at + 1] not in (0xC4, 0xC8, 0xCC)):
        at += 2 + int.from_bytes(picture[at + 2:at + 4], "big")
    height, width = (int.from_bytes(picture[at + start:at + start + 2], "big") for start in (5, 7))
    return width, height


@unittest.skipUnless(plugin.FFMPEG, "needs ffmpeg")
class Picture(Served):
    def setUp(self):
        super().setUp()
        self.video(self.laptop, self.t0)        # 320 by 240 pixels
        self.running = self.program()
        self.at = plugin.local(self.t0 + 2)

    def screen(self, args):
        """What is answered to a call of `jobos_screen`: the text as the tool's object, and
        the bytes of the picture that is beside it."""
        result = self.running.ask("tools/call", {"name": "jobos_screen", "arguments": args})[
            "result"]
        self.assertIs(result["isError"], False, result)
        text, image = result["content"]
        self.assertEqual(sorted(text), ["text", "type"])
        self.assertEqual(sorted(image), ["data", "mimeType", "type"])
        self.assertEqual((text["type"], image["type"], image["mimeType"]),
                         ("text", "image", "image/jpeg"))
        return json.loads(text["text"]), base64.b64decode(image["data"], validate=True)

    def by_the_plugin(self, args):
        return json.loads(super().by_the_plugin(self.running, "jobos_screen", args))

    def is_the_plugins_with_another_note(self, answer, args):
        """Hold what is answered to what the plugin answers to `args`, but for the note."""
        own = self.by_the_plugin(args)
        self.assertEqual(own["note"], "A JPEG file. Look at it with your image tool.")
        self.assertEqual(answer, own | {"note": NOTE})

    def test_the_picture_is_the_file_that_the_tool_wrote(self):
        for args in ({"width": 160}, {}):
            with self.subTest(args=args):
                answer, picture = self.screen(args | {"at": self.at})
                written = Path(answer["path"])
                self.assertEqual(written.read_bytes(), picture)
                self.assertEqual(written.parent.parent.parent, self.running.where)

    def test_it_has_the_width_that_was_asked(self):
        for width in (160, 640, "320"):
            with self.subTest(width=width):
                args = {"at": self.at, "width": width}
                answer, picture = self.screen(args)
                self.assertEqual(size(picture)[0], int(width))
                self.is_the_plugins_with_another_note(answer, args)

    def test_without_a_width_it_is_1600_pixels_wide(self):
        for args in ({"at": self.at}, {"at": self.at, "width": None}, {"computer": "laptop"}):
            with self.subTest(args=args):
                answer, picture = self.screen(args)
                self.assertEqual(size(picture), (1600, 1200))
                self.is_the_plugins_with_another_note(answer, args | {"width": 1600})

    def test_a_refusal_carries_no_picture_and_is_the_tools_own(self):
        for args, code in (({"at": plugin.local(self.t0 - 86400)}, None),
                           ({"at": plugin.local(self.t0 - 86400), "width": 160}, None),
                           ({"at": self.at, "width": 8}, "bad_query"),
                           ({"at": self.at, "width": 0}, "bad_query"),
                           ({"at": self.at, "width": "wide"}, None)):
            with self.subTest(args=args):
                text, failed = self.call(self.running, "jobos_screen", args)
                self.assertEqual(json.loads(text), self.by_the_plugin(args))
                self.assertEqual(json.loads(text).get("code"), code)
                self.assertIs(failed, False)
                result = self.running.ask("tools/call", {
                    "name": "jobos_screen", "arguments": args})["result"]
                self.assertEqual([item["type"] for item in result["content"]], ["text"])


class OtherFiles(Case):
    def content(self, name, **args):
        """What a tool answers whose result holds no picture, and whether it is an error."""
        result = self.program(start=("-c", FILES)).ask(
            "tools/call", {"name": name, "arguments": args})["result"]
        [text] = result["content"]
        return json.loads(text["text"]), result["isError"]

    def test_a_file_that_another_tool_names_is_not_taken_for_a_picture(self):
        answer, failed = self.content("jobos_file")
        self.assertEqual((sorted(answer), failed), (["note", "path"], False))
        self.assertEqual(answer["note"], "A file.")

    def test_a_picture_that_is_gone_before_it_is_read_is_told_as_a_failure(self):
        answer, failed = self.content("jobos_screen", at="gone")
        self.assertEqual((sorted(answer), failed), (["error", "failed"], True))
        self.assertTrue(answer["error"].startswith("FileNotFoundError: "), answer)

    def test_the_note_of_a_picture_is_this_programs_whatever_the_tools_answer_has(self):
        result = self.program(start=("-c", FILES)).ask(
            "tools/call", {"name": "jobos_screen", "arguments": {}})["result"]
        text, image = result["content"]
        answer = json.loads(text["text"])
        self.assertEqual((sorted(answer), answer["note"]), (["note", "path"], NOTE))
        self.assertEqual((image["type"], result["isError"]), ("image", False))


if __name__ == "__main__":
    unittest.main()
