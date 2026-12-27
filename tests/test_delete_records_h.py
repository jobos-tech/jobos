"""What somebody looks for in the notes of a job. The words are those of the notes, which a person
can have deleted, and the server's log has none of them, also of a request that is refused."""

import unittest
from unittest import mock

from tests import test_text_api

JOB = test_text_api.JOB


class TheLog(test_text_api.Asked):
    WORDS, QUERY = test_text_api.TheLog.WORDS, test_text_api.TheLog.QUERY
    logged, raw = test_text_api.TheLog.logged, test_text_api.TheLog.raw
    assertKept = test_text_api.TheLog.assertKept

    def setUp(self):
        super().setUp()
        self.store.notes.write("acme", {"kind": "fact", "title": "The plan",
                                        "text": " ".join(self.WORDS)})

    def test_a_question_that_is_answered(self):
        for query in (f"words={self.QUERY}", f"kind=fact&words={self.QUERY}&limit=5"):
            with self.subTest(query=query):
                path = f"{JOB}/notes?{query}"
                self.assertEqual(len(self.ask(path)[1]["notes"]), 1)
                self.assertKept(self.logged(self.ask, path), f'"GET {JOB}/notes?" 200 -')

    def test_a_question_that_is_refused(self):
        for path, status in ((f"{JOB}/notes?words={self.QUERY}&limit=0", 400),
                             (f"{JOB}/notes?kind=none&words={self.QUERY}", 400),
                             (f"/v1/owner/jobs/globex/notes?words={self.QUERY}", 404)):
            address = path.partition("?")[0]
            self.assertKept(self.logged(self.ask, path), f'"GET {address}?" {status} -')
        path = f"{JOB}/notes?words={self.QUERY}"
        key = self.service.page.exchange(self.service.page.ticket())
        for asked, line in (({"token": "wrong"}, f'"GET {JOB}/notes?" 401 -'),
                            ({"token": key}, f'"GET {JOB}/notes?" 403 -'),
                            ({"method": "POST"}, f'"POST {JOB}/notes?" 400 -')):
            with self.subTest(line=line):
                self.assertKept(self.logged(self.ask, path, **asked), line)

    def test_a_question_that_fails_inside_the_server(self):
        path = f"{JOB}/notes?words={self.QUERY}"
        for error, status, there in ((RuntimeError("no such thing"), 500, "RuntimeError"),
                                     (OSError("the disk is full"), 507, "the disk is full")):
            with self.subTest(status=status), \
                    mock.patch.object(type(self.store.notes), "asked", side_effect=error):
                self.assertKept(self.logged(self.ask, path), f"GET {JOB}/notes? failed", there,
                                f'"GET {JOB}/notes?" {status} -')

    def test_a_question_with_a_blank_in_its_address(self):
        """The library that reads the request complains of such a line and repeats it, or its last
        word where it takes that for the version."""
        for request_line in (f"GET {JOB}/notes?words={' '.join(self.WORDS)} HTTP/1.1",
                             f"GET {JOB}/notes?words={' '.join(self.WORDS)}",
                             f"GET {JOB}/notes?words=' {' '.join(self.WORDS)}' HTTP/1.1",
                             f"GET {JOB}/notes?words={self.QUERY}\u00a0 HTTP/1.1",
                             f"BREW {JOB}/notes?words={self.QUERY} HTTP/1.1"):
            with self.subTest(request_line=request_line):
                method = request_line.partition(" ")[0]
                self.assertKept(self.logged(self.raw, request_line),
                                f'"{method} {JOB}/notes?" ')

    def test_an_address_that_only_resembles_it_is_written_as_it_was_asked(self):
        for path in (f"{JOB}/notes", f"{JOB}/footnotes?words=one", f"{JOB}/notes/n_1?words=one"):
            with self.subTest(path=path):
                self.assertIn(f'"GET {path} HTTP/1.1" ', self.logged(self.ask, path))


if __name__ == "__main__":
    unittest.main()
