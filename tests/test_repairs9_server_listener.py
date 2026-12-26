"""How many connections the server's listener has the system keep for it until it takes them.

A page gives up a request and makes a new one at every step along the bar of a day, and each
can come with a connection of its own. What the system does with one that finds no place
differs: macOS refuses it, and Linux lets it wait. So the listener takes none here, and a
connection without a place fails on both.
"""

import socket
import unittest

from jobos.server import app


class TheQueue(unittest.TestCase):
    def test_the_connections_of_a_person_who_clicks_quickly_all_have_a_place(self):
        server = app.make_server(None)
        self.addCleanup(server.server_close)
        for _ in range(20):
            self.addCleanup(socket.create_connection(server.server_address, timeout=10).close)

    def test_it_is_as_long_as_macos_lets_it_be(self):
        """A Mac gives 128 places at most where nobody has set it otherwise."""
        self.assertGreaterEqual(app.Listener.request_queue_size, 128)


if __name__ == "__main__":
    unittest.main()
