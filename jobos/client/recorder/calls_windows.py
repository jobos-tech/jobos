"""Which programs use the sound on Windows. The feeder of the sound asks, and `calls` judges by the
answer whether a call goes on.

Windows keeps a session for each program on each sound device that it uses, and says of each session
whether something runs in it and of which process it is. The sessions of every device count and not
those of the default ones alone, because a calling program lets the person choose a headset of its
own.
"""

from __future__ import annotations

import ctypes
import os
from collections.abc import Iterator
from ctypes import POINTER, byref, c_int, c_uint32, c_void_p, c_wchar_p

from jobos.client.recorder.windows import GUID, RECORD, RENDER, call, function, release

MANAGER = "77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f"    # IAudioSessionManager2
CONTROL = "bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"    # IAudioSessionControl2
ACTIVE = 1      # of a device DEVICE_STATE_ACTIVE, of a session AudioSessionStateActive


def users(enumerator) -> tuple[set[str], set[str]]:
    """The programs that listen to a microphone and those that play. Raises OSError where Windows
    does not tell. JobOS is not among them: its feeder reads the microphone and what is played."""
    home = os.environ.get("SystemRoot", r"C:\Windows")
    own = program(file_of(os.getpid()), home)
    return tuple({program(path, home) for path in map(file_of, processes(enumerator, flow))}
                 - {own, ""} for flow in (RECORD, RENDER))


def program(path: str, home: str) -> str:
    """What stands for the program of a process, by the path of its file: the directory in which it
    lies. A browser and a calling program have their helpers there. Of what Windows has in its own
    directory `home` each file is a program."""
    path = path.lower()
    folder = path.rpartition("\\")[0]
    return path if f"{folder}\\".startswith(home.lower().rstrip("\\") + "\\") else folder


def processes(enumerator, flow) -> set[int]:
    """The processes with a session in which something runs, on the devices of one direction."""
    found = set()
    # IMMDeviceEnumerator::EnumAudioEndpoints.
    for device in _each(_object(enumerator, 3, flow, ACTIVE, types=(c_int, c_uint32))):
        try:
            found |= _of(device)
        except OSError:
            continue        # the device has gone, or its driver has no sessions
    return found


def _of(device) -> set[int]:
    # IMMDevice::Activate, with CLSCTX_ALL, then IAudioSessionManager2::GetSessionEnumerator.
    manager = _object(device, 3, byref(GUID(MANAGER)), 23, None,
                      types=(POINTER(GUID), c_uint32, c_void_p))
    try:
        found = set()
        for session in _each(_object(manager, 5)):
            if _number(session, 3) != ACTIVE:       # IAudioSessionControl::GetState
                continue
            # IUnknown::QueryInterface, then IAudioSessionControl2::GetProcessId.
            control = _object(session, 0, byref(GUID(CONTROL)), types=(POINTER(GUID),))
            try:
                found.add(_number(control, 14))
            finally:
                release(control)
        return found - {0}      # the sounds of Windows itself
    finally:
        release(manager)


def _each(collection) -> Iterator[c_void_p]:
    """The objects of a collection, each given up when the next one is asked for. The ones of the
    devices and of the sessions have the same two methods: GetCount, and one by the number."""
    try:
        for number in range(_number(collection, 3)):
            one = _object(collection, 4, number, types=(c_uint32,))
            try:
                yield one
            finally:
                release(one)
    finally:
        release(collection)


def _object(obj, index, *args, types=()) -> c_void_p:
    """What a method hands out through its last argument, which is another object."""
    found = c_void_p()
    call(obj, index, *args, byref(found), types=(*types, POINTER(c_void_p)))
    return found


def _number(obj, index) -> int:
    """The same for a number."""
    found = c_uint32()
    call(obj, index, byref(found), types=(POINTER(c_uint32),))
    return found.value


def file_of(process: int) -> str:
    """The path of the file that a process runs, "" where Windows does not let it be opened."""
    # 0x1000 is PROCESS_QUERY_LIMITED_INFORMATION, which is granted for a program with an
    # administrator's rights too.
    handle = function("kernel32", "OpenProcess", c_void_p, c_uint32, c_int, c_uint32)(
        0x1000, 0, process)
    if not handle:
        return ""
    try:
        room, size = ctypes.create_unicode_buffer(1024), c_uint32(1024)
        function("kernel32", "QueryFullProcessImageNameW", c_int, c_void_p, c_uint32, c_wchar_p,
                 c_void_p)(handle, 0, room, byref(size))
        return room.value
    finally:
        function("kernel32", "CloseHandle", c_int, c_void_p)(handle)
