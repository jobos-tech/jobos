"""What the log of the windows says in the texts about a day's work (`jobos.server.digest`): the
title of a window without the name of its application."""

import unittest

from jobos.server import digest


class BareTitle(unittest.TestCase):
    def bare(self, name: str | None, title: str | None) -> str:
        return digest.bare_title({"name": name, "title": title})

    def test_the_name_of_the_application_goes_from_the_end_of_a_title(self):
        for name, title, bare in (
                ("Google Chrome", "Travel request - Google Chrome", "Travel request"),
                ("Firefox", "Booking rules - Wiki \u2014 Mozilla Firefox", "Booking rules - Wiki"),
                ("Microsoft Word", "offer.docx - Word", "offer.docx"),
                ("Microsoft Teams", "The team | Microsoft Teams", "The team"),
                ("LibreOffice", "offer.odt \u2013 LibreOffice Writer", "offer.odt"),
                ("Slack", "Slack", ""), ("Text Editor", "text editor", "")):
            with self.subTest(title=title):
                self.assertEqual(self.bare(name, title), bare)

    def test_everything_else_stays_as_it_is(self):
        for name, title in (
                ("Files", "Photographs of the shelves"), ("Notes", "Meeting notes"),
                ("Notes", "Shopping - my notes for Friday"), ("Terminal", "user@laptop: ~"),
                ("Code", "stock.py-code"), ("", "Which gate - Friday"), (None, "Which - gate"),
                ("Writer", ""), ("Word", "Word - offer.docx")):
            with self.subTest(title=title):
                self.assertEqual(self.bare(name, title), title)
        self.assertEqual(self.bare("Writer", None), "")


if __name__ == "__main__":
    unittest.main()
