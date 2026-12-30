"""Whose browser the server's page is opened for. A browser is started with the address that signs
it in, and every account of a Linux computer can read with what a program was started. So the ticket
in the address is of use to the account of the server alone.

A second account takes an administrator to make. The one test that needs it runs where the tests are
run by one, and the others say who is at the other end.
"""

import json
import os
import queue
import socket
import struct
import subprocess
import sys
import threading
import unittest
from unittest import mock

from jobos.server import page
from tests.test_server_page import OWNER, PageCase

LINUX = os.path.exists("/proc/net/tcp")
ROOT = getattr(os, "geteuid", lambda: None)() == 0
NOBODY = 65534

# What a program does that looks for the address among the command lines of all programs and is
# quicker than the browser. It prints the server's answer. It takes the address of this server
# alone, because tests that run beside this one start browsers with theirs.
WATCHER = """
import http.client, os, re, sys
address = rb"127\\.0\\.0\\.1:%s/#ticket=([\\w-]{40,})" % sys.argv[1].encode()
found = None
while not found:
    for number in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{number}/cmdline", "rb") as file:
                found = found or re.search(address, file.read())
        except OSError:
            pass
connection = http.client.HTTPConnection("127.0.0.1", int(sys.argv[1]), timeout=10)
connection.request("POST", "/v1/page/session", b'{"ticket": "%s"}' % found[1])
print(os.geteuid(), connection.getresponse().read().decode())
"""


class TheAccount(PageCase):
    def exchange(self, ticket):
        return self.ask("POST", "/v1/page/session", {"ticket": ticket})

    def at_the_other_end(self, account):
        return mock.patch.object(page, "_account_of", return_value=account)

    def test_a_browser_of_another_account_gets_no_key_and_the_ticket_stays_good(self):
        ticket = self.ticket()
        with mock.patch.object(os, "geteuid", return_value=1000, create=True):
            for other in (1001, 33, NOBODY):
                with self.at_the_other_end(other):
                    answer = self.exchange(ticket)
                    self.assertEqual(answer.error, (403, "another_account"))
                    self.assertNotIn("key", answer.json())
            with self.at_the_other_end(1000):
                self.assertEqual(self.exchange(ticket).status, 201)

    def test_an_administrator_and_a_connection_that_nobody_knows_are_let_through(self):
        """An administrator can read the owner token. A program of theirs can also be the end of a
        tunnel through which the owner comes."""
        with mock.patch.object(os, "geteuid", return_value=1000, create=True):
            for account in (0, None):
                with self.subTest(account=account), self.at_the_other_end(account):
                    self.assertEqual(self.exchange(self.ticket()).status, 201)

    def test_a_ticket_that_is_no_good_is_not_told_to_another_account(self):
        with mock.patch.object(os, "geteuid", return_value=1000, create=True), \
                self.at_the_other_end(1001):
            self.assertEqual(self.exchange("wrong").error, (403, "another_account"))

    def watched(self, ticket, **account):
        """Start a program with the address, and have one that looks for it among the command lines
        exchange the ticket. Returns the account of the latter and the server's answer."""
        started = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)",
                                    f"http://127.0.0.1:{self.port}/#ticket={ticket}"])
        try:
            done = subprocess.run(
                [os.path.realpath(sys.executable), "-I", "-c", WATCHER, str(self.port)], cwd="/",
                env={}, timeout=60, capture_output=True, text=True, **account)
        finally:
            started.kill()
            started.wait()
        self.assertEqual(done.returncode, 0, done.stderr)
        number, _, answer = done.stdout.partition(" ")
        return int(number), json.loads(answer)

    @unittest.skipUnless(LINUX, "Linux alone says whose a connection is")
    def test_a_program_that_asks_and_is_gone_does_not_use_the_ticket_up(self):
        """Nobody would have the key then, and the person would read that the address was used."""
        ticket, account_of = self.ticket(), page._account_of
        gone, asked = threading.Event(), queue.SimpleQueue()

        def once_it_is_gone(connection):
            asked.put(threading.current_thread())
            gone.wait(10)
            return account_of(connection)

        body = json.dumps({"ticket": ticket}).encode()
        with mock.patch.object(page, "_account_of", once_it_is_gone):
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as program:
                program.sendall(b"POST /v1/page/session HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n"
                                b"Content-Length: %d\r\n\r\n%s" % (self.port, len(body), body))
                answers = asked.get(timeout=10)
            gone.set()
            answers.join(10)
        self.assertEqual(self.exchange(ticket).status, 201)

    @unittest.skipUnless(LINUX, "Linux alone shows an account the command lines of the others")
    def test_a_program_of_the_servers_own_account_finds_the_address_and_is_let_in(self):
        """The control of the next test. Such a program can read the owner token as well."""
        account, answer = self.watched(self.ticket())
        self.assertEqual((account, "key" in answer), (os.geteuid(), True))

    @unittest.skipUnless(LINUX and ROOT, "needs an administrator, who can be a second account")
    def test_a_program_of_another_account_finds_the_address_and_gets_no_key(self):
        ticket = self.ticket()
        nobody = {"user": NOBODY, "group": NOBODY, "extra_groups": []}
        python = os.path.realpath(sys.executable)
        try:
            can = subprocess.run([python, "-I", "-c", "import http.client"], cwd="/", env={},
                                 capture_output=True, timeout=60, **nobody).returncode == 0
        except PermissionError:
            can = False
        if not can:
            self.skipTest(f"another account cannot start {python}")
        account, answer = self.watched(ticket, **nobody)
        self.assertEqual((account, answer["error"]), (NOBODY, "another_account"))
        self.assertEqual(self.exchange(ticket).status, 201, "it is still good for the owner")


@unittest.skipUnless(LINUX, "Linux alone says whose a connection is")
class WhoseConnection(unittest.TestCase):
    """What Linux says of a real connection."""

    def connected(self, family, address):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        other = socket.socket(family)
        self.addCleanup(other.close)
        other.connect((address, listener.getsockname()[1]))
        ours, _ = listener.accept()
        self.addCleanup(ours.close)
        return ours, other

    def test_it_is_that_of_the_program_that_connected(self):
        ours, _ = self.connected(socket.AF_INET, "127.0.0.1")
        self.assertEqual(page._account_of(ours), os.geteuid())

    def test_a_socket_of_ipv6_is_found_as_well(self):
        """Firefox has such a one for an address of IPv4."""
        try:
            ours, _ = self.connected(socket.AF_INET6, "::ffff:127.0.0.1")
        except OSError as error:
            self.skipTest(f"no IPv6 here: {error}")
        self.assertEqual(ours.getpeername()[0], "127.0.0.1")
        self.assertEqual(page._account_of(ours), os.geteuid())

    def test_the_other_end_counts_and_not_the_servers_own(self):
        """Both are in the file, each with its account."""
        ours, other = self.connected(socket.AF_INET, "127.0.0.1")
        ends = [page._written(socket.inet_aton(one[0]), one[1])
                for one in (ours.getsockname(), ours.getpeername())]
        rows = "".join(f" {number}: {here} {there} 01 0:0 0:0 0 {account} 0 7\n" for
                       number, (here, there, account) in enumerate((
                           (ends[0], ends[1], 1000), (ends[0], "0100007F:0001", 1003),
                           (ends[1], ends[0], 1002))))
        with mock.patch.object(page, "open", mock.mock_open(read_data=rows), create=True):
            self.assertEqual(page._account_of(ours), 1002)

    def test_one_that_its_program_has_closed_is_nobodys(self):
        ours, other = self.connected(socket.AF_INET, "127.0.0.1")
        other.shutdown(socket.SHUT_WR)
        self.assertEqual(page._account_of(ours), os.geteuid(), "it can still read an answer")
        other.close()
        self.assertEqual(page._account_of(ours), -1)

    def test_one_that_was_reset_ends_the_request_without_a_word(self):
        ours, other = self.connected(socket.AF_INET, "127.0.0.1")
        other.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        other.close()
        self.assertRaises(ConnectionAbortedError, page._account_of, ours)

    def test_nobody_is_known_where_the_system_does_not_say_it(self):
        ours, _ = self.connected(socket.AF_INET, "127.0.0.1")
        with mock.patch.object(page, "open", side_effect=FileNotFoundError, create=True):
            self.assertIsNone(page._account_of(ours))
        with mock.patch.object(page, "open", mock.mock_open(read_data="sl local_address\n"),
                               create=True):
            self.assertIsNone(page._account_of(ours))


if __name__ == "__main__":
    unittest.main()
