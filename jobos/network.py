"""How JobOS, and what it starts, reaches the network that this computer is in.

A company often lets its computers out through a proxy alone. Such a proxy can open the encrypted
connections and close them again with a certificate of the company's own authority, which the
system's store of certificates has. JobOS has no setting for either. It takes the proxy from where
the system or the terminal has it, and trusts what the system's store trusts. It asks nobody for a
way around, and no check of a certificate is ever left out because one has failed.
"""

from __future__ import annotations

import contextlib
import os
import ssl
import sys

UV_STORE = ("UV_TLS_CA_STORE", "UV_SYSTEM_CERTS", "UV_NATIVE_TLS")
"""The variables that tell uv which authorities to trust. uv has changed the word twice: it knows
the first from 0.13.17 on, the second from 0.11 on, and the third before 0.14. A uv passes over the
ones that it does not know, and says nothing of the third where one of the others stands beside
it."""


def context() -> ssl.SSLContext:
    """What JobOS checks the certificate of a server with, for every https request of its own:
    Python's default, without the flag `ssl.VERIFY_X509_STRICT`.

    With that flag, which the default has since Python 3.13, a certificate is refused that lacks a
    part which RFC 5280 asks for. The authorities of many companies do, as the identifier of their
    key. So the same JobOS would work behind such a proxy with one Python and not with the next,
    while the browsers, `curl` and uv work there. What makes a certificate one to trust is checked
    as ever: that an authority of the system's store has signed it, that it is for the name of the
    server, and that it is neither old nor from the future.

    On macOS Python does not read the keychain, where a company puts its authority, so a certificate
    of that one is refused there."""
    made = ssl.create_default_context()
    made.verify_flags &= ~ssl.VERIFY_X509_STRICT
    made.set_alpn_protocols(["http/1.1"])       # as `http.client` has it in one that it makes
    return made


def for_models() -> None:
    """Have `huggingface_hub`, the package that fetches the model for calls, check certificates
    without that flag as well (see `context`), from now on and in this process.

    It asks the publisher of the model with a client that it makes itself, and lets a program give
    it another one. The one that it gets here has the context that its own would have, less the
    flag, and what the package has set in its own: its hook for each request, that it follows to
    another address, and no limit for the time. Where the package has no such way, or something of
    this fails, it goes on with its own client."""
    with contextlib.suppress(Exception):
        import huggingface_hub
        own = huggingface_hub.get_session()
        checks = sys.modules[type(own).__module__].create_ssl_context()
        checks.verify_flags &= ~ssl.VERIFY_X509_STRICT
        same = {name: getattr(own, name) for name in ("event_hooks", "follow_redirects", "timeout")}

        def client() -> object:
            return type(own)(verify=checks, **same)

        client().close()                    # one that cannot be made fails here, not in a fetch
        huggingface_hub.set_client_factory(client)


def for_uv(system: str | None = None) -> dict[str, str]:
    """The variables with which uv trusts what the system trusts. None where this process has one of
    them: then the person has chosen. A choice in uv's file of settings, `uv.toml`, is not looked
    at, and uv takes a variable before it.

    On Linux uv goes by a list of authorities that it brings along, and is told to trust the
    system's beside it. One before 0.13.17 can go by the one or the other: it takes the system's
    then, and fetches nothing on a system that has no store. On Windows and macOS uv goes by the
    system's store alone since 0.14, and is told so for an older one that knows the second of the
    words. For one that is older still nothing is said on Windows: it took the certificates that
    lie in the store at that moment, and Windows fetches many only when one of its own programs
    asks for them."""
    if any(os.environ.get(name) for name in UV_STORE):
        return {}
    system = system or sys.platform
    told = {"UV_SYSTEM_CERTS": "true"}
    if system != "win32":
        told["UV_NATIVE_TLS"] = "true"
    if system not in ("win32", "darwin"):
        told["UV_TLS_CA_STORE"] = "system,bundled"
    return told
