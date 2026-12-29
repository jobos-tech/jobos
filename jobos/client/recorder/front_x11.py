"""An X display as the feeder of the picture asks about it: how large it is.

The X server is asked through `libxcb`, the library that speaks its protocol. It is there wherever a
program for X runs, and ffmpeg reads the display through it as well. A question that the server
refuses, such as one about a window that has just gone, is answered with nothing there, and a
server that goes away ends no program.

The library is reached through `ctypes` alone, and only inside the functions, so the module imports
on every system.
"""

from __future__ import annotations

import ctypes
import os
from ctypes import POINTER, Structure, byref, c_char_p, c_int, c_int16, c_uint8, c_uint16
from ctypes import c_uint32, c_void_p


class Cookie(Structure):
    """What `libxcb` gives for a question whose answer is fetched later."""

    _fields_ = [("sequence", ctypes.c_uint)]


class Screens(Structure):
    """xcb_screen_iterator_t. A screen begins with the number of its root window."""

    _fields_ = [("root", POINTER(c_uint32)), ("rest", c_int), ("index", c_int)]


class Geometry(Structure):
    """xcb_get_geometry_reply_t: a window's place in the one that it is part of, and its size."""

    _fields_ = [("kind", c_uint8), ("depth", c_uint8), ("sequence", c_uint16),
                ("length", c_uint32), ("root", c_uint32), ("x", c_int16), ("y", c_int16),
                ("width", c_uint16), ("height", c_uint16), ("border", c_uint16)]


class Display:
    """A connection to the X server that the variable `DISPLAY` names. Several threads may use it at
    once."""

    def __init__(self):
        """Raises OSError where `libxcb` is not there or the X server does not answer."""
        self.xcb, self.libc = ctypes.CDLL("libxcb.so.1"), ctypes.CDLL(None)
        self.libc.free.argtypes = [c_void_p]
        number = c_int()
        self.connection = self.call("xcb_connect", c_void_p, (c_char_p, None),
                                    (c_void_p, byref(number)))
        if self.broken():
            self.close()
            raise OSError(f"the X display {os.environ.get('DISPLAY', '')} does not answer")
        setup = self.call("xcb_get_setup", c_void_p, (c_void_p, self.connection))
        screens = self.call("xcb_setup_roots_iterator", Screens, (c_void_p, setup))
        for _ in range(number.value):
            self.call("xcb_screen_next", None, (c_void_p, byref(screens)))
        self.root = screens.root[0]

    def call(self, name, result, *arguments):
        """Call a function of `libxcb`. Each argument is given with its type."""
        function = getattr(self.xcb, name)
        function.restype, function.argtypes = result, [kind for kind, _ in arguments]
        return function(*(value for _, value in arguments))

    def broken(self) -> bool:
        return self.call("xcb_connection_has_error", c_int, (c_void_p, self.connection)) != 0

    def ask(self, what, *arguments) -> Cookie:
        """Send the question `what` to the server."""
        return self.call(f"xcb_{what}", Cookie, (c_void_p, self.connection), *arguments)

    def answer(self, what, cookie, form):
        """The server's answer to a question, as a `form` of its own; None where it refused it.
        Raises OSError once the server is gone."""
        found = self.call(f"xcb_{what}_reply", c_void_p, (c_void_p, self.connection),
                          (Cookie, cookie), (c_void_p, None))
        if not found:
            if self.broken():
                raise OSError("the X server has gone")
            return None
        try:
            return form.from_buffer_copy(ctypes.string_at(found, ctypes.sizeof(form)))
        finally:
            self.libc.free(found)

    def size(self) -> tuple[int, int]:
        """The width and the height of the display at this moment, in pixels."""
        found = self.answer("get_geometry", self.ask("get_geometry", (c_uint32, self.root)),
                            Geometry)
        return found.width, found.height

    def close(self) -> None:
        self.call("xcb_disconnect", None, (c_void_p, self.connection))
