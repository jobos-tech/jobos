"""A stand-in for a program that listens on this computer where a JobOS server would.

Whatever holds the owner token asks the listener at the server's address to show that it
holds the token too, before it sends it (`GET /v1/owner/proof`). The stand-in answers `GET
/v1/health` as a JobOS server does, answers that question as a test tells it to, and notes
every request it is sent with its headers, so that a test sees whether the token left.
"""

import hashlib
import hmac
import http.client
import json
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


def proof(token, nonce, port):
    """The proof that a holder of `token` that listens on `port` gives for `nonce`."""
    message = "jobos proof\n" + nonce + "\n" + str(port)
    return hmac.new(token.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def shown(token, handler):
    """What a holder of `token` answers to the question that `handler` was sent, for a
    stand-in that is written out where it is used."""
    nonce = parse_qs(urlsplit(handler.path).query).get("nonce", [""])[0]
    return {"proof": proof(token, nonce, handler.server.server_address[1])}


# Ways to answer the question. Each takes the nonce that was asked with and the port of
# the stand-in, and gives the status and the body: bytes, or what is written as JSON. No
# status, None, has the body sent as it is, as a program does that speaks no HTTP. Nothing
# at all, None, closes the connection without an answer.

def holder(token):
    """As a listener does that holds `token`."""
    return lambda nonce, port: (200, {"proof": proof(token, nonce, port)})


def passing_on(to_port):
    """With what the listener on `to_port` answers: a program that holds no token and asks
    the server that does."""
    def answers(nonce, port):
        connection = http.client.HTTPConnection("127.0.0.1", to_port, timeout=10)
        try:
            connection.request("GET", f"/v1/owner/proof?nonce={nonce}")
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()
    return answers


STRANGERS = {
    "a wrong proof": holder("the-token-of-another-installation"),
    "no proof": lambda nonce, port: (404, {"error": "not_found",
                                           "message": "there is nothing at this address"}),
    "no JSON": lambda nonce, port: (200, b"<html><body>It works!</body></html>"),
}
"""How a program that does not hold the token can answer the question, by what it gives."""


class _Listener(ThreadingHTTPServer):
    daemon_threads = False      # closing the listener then waits for every answer

    def server_bind(self):
        # Without the question to the resolver that `HTTPServer` asks about its own name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class StandIn:
    """A listener on a free port of 127.0.0.1 that ends with the test `test`.

    `answers` is how it answers the question, one of the ways above. `other`, given the
    method and the path, answers in the same way every request that is neither the question
    nor `GET /v1/health`. Without it such a request is answered `200 {"ok": true}`.

    `asked` holds every request: the method, the path, and the headers by their names in
    lower case. `nonces` holds the nonce of every question.
    """

    def __init__(self, test, answers, other=None):
        self.answers = answers
        self.other = other or (lambda method, path: (200, {"ok": True}))
        self.asked, self.nonces = [], []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                stand_in.reply(self, "GET")

            def do_POST(self):
                stand_in.reply(self, "POST")

            def log_message(self, format, *args):
                pass

        self.listener = _Listener(("127.0.0.1", 0), Handler)
        self.port = self.listener.server_address[1]
        thread = threading.Thread(target=self.listener.serve_forever, args=(0.02,))
        thread.start()
        test.addCleanup(self.listener.server_close)
        test.addCleanup(thread.join, 10)
        test.addCleanup(self.listener.shutdown)

    def reply(self, handler, method):
        url = urlsplit(handler.path)
        handler.rfile.read(int(handler.headers.get("Content-Length") or 0))
        self.asked.append((method, url.path,
                           {name.lower(): value for name, value in handler.headers.items()}))
        if (method, url.path) == ("GET", "/v1/health"):
            answer = 200, {"ok": True, "version": "0.0.1"}
        elif (method, url.path) == ("GET", "/v1/owner/proof"):
            self.nonces.append(parse_qs(url.query).get("nonce", [""])[0])
            answer = self.answers(self.nonces[-1], self.port)
        else:
            answer = self.other(method, url.path)
        if answer is None:
            handler.close_connection = True
            return
        status, body = answer
        if status is None:
            handler.wfile.write(body)
            handler.close_connection = True
            return
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        handler.send_response(status)
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers()
        handler.wfile.write(data)

    def requests(self):
        """The method and the path of every request, in the order they came."""
        return [(method, path) for method, path, _ in self.asked]

    def credentials(self):
        """Every `Authorization` header that was sent: none where no token left."""
        return [headers["authorization"] for _, _, headers in self.asked
                if "authorization" in headers]
