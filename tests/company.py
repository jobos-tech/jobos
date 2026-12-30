"""The network of a company, for the tests: an authority that signs certificates, a server that
shows one, and a proxy that opens every encrypted connection and closes it again with a certificate
of that authority.

The certificates are made here with the standard library alone, so that they are there on every
system, also on one without the program `openssl`. The keys are on the curve P-256 and new in each
run. Nothing here is fit for anything but a test."""

import base64
import hashlib
import secrets
import socket
import ssl
import threading
import time

_P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
      0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)

DAY = 86400


def _sum(one, two):
    if one is None or two is None:
        return one or two
    (x1, y1), (x2, y2) = one, two
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    slope = ((3 * x1 * x1 - 3) * pow(2 * y1, -1, _P) if one == two
             else (y2 - y1) * pow(x2 - x1, -1, _P))
    x = (slope * slope - x1 - x2) % _P
    return x, (slope * (x1 - x) - y1) % _P


def _times(number, point=_G):
    total = None
    while number:
        if number & 1:
            total = _sum(total, point)
        point, number = _sum(point, point), number >> 1
    return total


def _der(tag, *parts):
    body = b"".join(parts)
    size = len(body)
    if size < 128:
        return bytes([tag, size]) + body
    digits = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(digits)]) + digits + body


def _number(value):
    return _der(2, value.to_bytes(value.bit_length() // 8 + 1, "big"))


def _name_of(words):
    """An object identifier, from its numbers."""
    first, second, *rest = map(int, words.split())
    out = [40 * first + second]
    for one in rest:
        digits = [one & 127]
        while one := one >> 7:
            digits.append(128 | one & 127)
        out += reversed(digits)
    return _der(6, bytes(out))


def _pem(kind, body):
    rows = base64.encodebytes(body).decode("ascii")
    return f"-----BEGIN {kind}-----\n{rows}-----END {kind}-----\n"


class Key:
    def __init__(self):
        self.secret = secrets.randbelow(_N - 1) + 1
        x, y = _times(self.secret)
        self.public = b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")
        self.identifier = hashlib.sha1(self.public).digest()

    def sign(self, body):
        digest = int.from_bytes(hashlib.sha256(body).digest(), "big")
        once = secrets.randbelow(_N - 1) + 1
        r = _times(once)[0] % _N
        return _der(0x30, _number(r),
                    _number(pow(once, -1, _N) * (digest + r * self.secret) % _N))

    def pem(self):
        return _pem("EC PRIVATE " + "KEY", _der(
            0x30, _number(1), _der(4, self.secret.to_bytes(32, "big")),
            _der(0xa0, _name_of("1 2 840 10045 3 1 7")), _der(0xa1, _der(3, b"\0", self.public))))


def _extension(name, body, critical=False):
    return _der(0x30, _name_of(name), _der(1, b"\xff") if critical else b"", _der(4, body))


def _certificate(subject, key, issuer, signer, first, last, extensions):
    def name(text):
        return _der(0x30, _der(0x31, _der(0x30, _name_of("2 5 4 3"), _der(12, text.encode()))))

    def moment(seconds):
        return _der(23, time.strftime("%y%m%d%H%M%SZ", time.gmtime(seconds)).encode())

    with_sha256 = _der(0x30, _name_of("1 2 840 10045 4 3 2"))
    body = _der(0x30, _der(0xa0, _number(2)), _number(secrets.randbits(120) + 1), with_sha256,
                name(issuer), _der(0x30, moment(first), moment(last)), name(subject),
                _der(0x30, _der(0x30, _name_of("1 2 840 10045 2 1"),
                                _name_of("1 2 840 10045 3 1 7")), _der(3, b"\0", key.public)),
                _der(0xa3, _der(0x30, *extensions)))
    return _pem("CERTIFICATE", _der(0x30, body, with_sha256, _der(3, b"\0", signer.sign(body))))


class Authority:
    """One that signs certificates. With `older` its own lacks what those of many companies lack:
    it names no identifier of its key and not what the key is for, and does not mark as critical
    that it is an authority."""

    def __init__(self, name="Example Ltd Authority", older=False):
        self.name, self.key, self.older = name, Key(), older
        extensions = [_extension("2 5 29 19", _der(0x30, _der(1, b"\xff")), not older)]
        if not older:
            extensions += [_extension("2 5 29 15", bytes([3, 2, 1, 6]), True),
                           _extension("2 5 29 14", _der(4, self.key.identifier))]
        now = time.time()
        self.pem = _certificate(name, self.key, name, self.key, now - 30 * DAY, now + 30 * DAY,
                                extensions)

    def signs(self, host, first=-DAY, last=DAY):
        """A certificate for `host` with its key, as text. It holds from `first` to `last`, in
        seconds from now."""
        key, now = Key(), time.time()
        extensions = [_extension("2 5 29 17", _der(0x30, _der(0x82, host.encode("ascii")))),
                      _extension("2 5 29 37", _der(0x30, _name_of("1 3 6 1 5 5 7 3 1"))),
                      _extension("2 5 29 14", _der(4, key.identifier))]
        if not self.older:
            extensions.append(_extension("2 5 29 35", _der(0x30, _der(0x80, self.key.identifier))))
        return key.pem() + _certificate(host, key, self.name, self.key, now + first, now + last,
                                        extensions)


def shows(directory, certificate):
    """The context of a server that shows `certificate`, which `Authority.signs` has made."""
    file = directory / f"shown-{secrets.token_hex(4)}.pem"
    file.write_text(certificate, encoding="ascii")
    made = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    made.load_cert_chain(file)
    return made


class Proxy:
    """A proxy on the loopback. `told` has the first line of each request to it, and `asked` the
    first line of each request that went through an opened connection, with the host in front.

    `authority` signs what it shows. `refuses` maps a host to the line of the status with which the
    proxy answers for it in the place of a connection, `blocks` one to the status that stands
    behind an opened connection. Every other request is answered with `answer`, as JSON."""

    def __init__(self, test, directory, authority, refuses=None, blocks=None, answer=b"{}"):
        self.directory, self.authority, self.answer = directory, authority, answer
        self.refuses, self.blocks = refuses or {}, blocks or {}
        self.told, self.asked, self.over = [], [], False
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.address = f"http://127.0.0.1:{self.listener.getsockname()[1]}"
        self.threads = [threading.Thread(target=self.listen, daemon=True)]
        self.threads[0].start()
        test.addCleanup(self.end)

    def listen(self):
        while True:
            peer, _ = self.listener.accept()
            if self.over:
                peer.close()
                return
            thread = threading.Thread(target=self.serve, args=(peer,), daemon=True)
            self.threads.append(thread)
            thread.start()

    @staticmethod
    def head(peer):
        head = b""
        while not head.endswith(b"\r\n\r\n") and (more := peer.recv(1)):
            head += more
        return head.decode("latin-1")

    def serve(self, peer):
        peer.settimeout(20)
        try:
            with peer:
                line = self.head(peer).partition("\r\n")[0]
                self.told.append(line)
                host = line.split(" ")[1].partition(":")[0]
                status = self.refuses.get(host, "200 Connection established")
                peer.sendall(f"HTTP/1.1 {status}\r\n\r\n".encode())
                if not status.startswith("200"):
                    return
                context = shows(self.directory, self.authority.signs(host))
                with context.wrap_socket(peer, server_side=True) as opened:
                    asked = self.head(opened).partition("\r\n")[0]
                    self.asked.append(f"{host} {asked}")
                    status = self.blocks.get(host, "200 OK")
                    body = b"<html>Example Ltd</html>" if host in self.blocks else self.answer
                    opened.sendall(f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n"
                                   "Connection: close\r\n\r\n".encode() + body)
        except (OSError, IndexError):
            pass            # whoever does not trust the certificate ends the connection

    def end(self):
        self.over = True
        socket.create_connection(self.listener.getsockname(), timeout=10).close()
        for thread in self.threads:
            thread.join(30)
        self.listener.close()
