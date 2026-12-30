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
import socket
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


def proof(token, nonce, address, port):
    """The proof that a holder of `token` gives for `nonce` over a connection whose end on
    its own side has the address `address` and the port `port`."""
    message = "jobos proof\n" + nonce + "\n" + address + "\n" + str(port)
    return hmac.new(token.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def shown(token, handler):
    """What a holder of `token` answers to the question that `handler` was sent, for a
    stand-in that is written out where it is used. The connection stays open, as one of the server
    does: what is asked with the token comes over the same one."""
    handler.protocol_version, handler.close_connection = "HTTP/1.1", False
    nonce = parse_qs(urlsplit(handler.path).query).get("nonce", [""])[0]
    return {"proof": proof(token, nonce, *handler.connection.getsockname()[:2])}


# Ways to answer the question. Each takes the nonce that was asked with, and the address
# and the port of the stand-in's own end of the connection that the question came over. It
# gives the status and the body: bytes, or what is written as JSON. No status, None, has
# the body sent as it is, as a program does that speaks no HTTP. Nothing at all, None,
# closes the connection without an answer.

def holder(token):
    """As a listener does that holds `token`: for its own end of the connection."""
    return lambda nonce, address, port: (200, {"proof": proof(token, nonce, address, port)})


def passing_on(to_port):
    """With what the listener on port `to_port` of 127.0.0.1 answers: a program that holds
    no token and asks the server that does."""
    def answers(nonce, address, port):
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
    "no proof": lambda nonce, address, port: (404, {
        "error": "not_found", "message": "there is nothing at this address"}),
    "no JSON": lambda nonce, address, port: (200, b"<html><body>It works!</body></html>"),
}
"""How a program that does not hold the token can answer the question, by what it gives."""


class _Listener(ThreadingHTTPServer):
    daemon_threads = False      # closing the listener then waits for every answer

    def server_bind(self):
        # Without the question to the resolver that `HTTPServer` asks about its own name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class _Listener6(_Listener):
    address_family = socket.AF_INET6


class StandIn:
    """A listener that ends with the test `test`, on a free port of 127.0.0.1 unless `bound`
    names another address and port of this computer. Where that address cannot be listened
    on, the test is skipped with a sentence that says so.

    `answers` is how it answers the question, one of the ways above. `other`, given the
    method and the path, answers in the same way every request that is neither the question
    nor `GET /v1/health`. Without it such a request is answered `200 {"ok": true}`.

    A connection stays open after an answer, as one of the server does. Without `keeps` it ends with
    the first, and whoever asks again has another connection.

    `asked` holds every request: the method, the path, and the headers by their names in
    lower case. `over` holds for each the connection that it came over, as the port of its other
    end. `nonces` holds the nonce of every question.
    """

    def __init__(self, test, answers, other=None, bound=("127.0.0.1", 0), keeps=True):
        self.answers = answers
        self.other = other or (lambda method, path: (200, {"ok": True}))
        self.asked, self.over, self.nonces = [], [], []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1" if keeps else "HTTP/1.0"
            timeout = 10        # a test that fails can leave its connection open, and has to end

            def do_GET(self):
                stand_in.reply(self, "GET")

            def do_POST(self):
                stand_in.reply(self, "POST")

            def do_PUT(self):
                stand_in.reply(self, "PUT")

            def log_message(self, format, *args):
                pass

        try:
            self.listener = (_Listener6 if ":" in bound[0] else _Listener)(bound, Handler)
        except OSError as error:
            test.skipTest(f"nothing can listen on {bound[0]}, port {bound[1]}, of this "
                          f"computer: {error}")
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
        self.over.append(handler.client_address[1])
        if (method, url.path) == ("GET", "/v1/health"):
            answer = 200, {"ok": True, "version": "0.0.1"}
        elif (method, url.path) == ("GET", "/v1/owner/proof"):
            self.nonces.append(parse_qs(url.query).get("nonce", [""])[0])
            answer = self.answers(self.nonces[-1], *handler.connection.getsockname()[:2])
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
