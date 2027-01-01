"""Who has rights in a directory of Windows, and how those of others are taken away.

Python makes a directory with the mode 0o700 so that it takes no rights from the one above it. The
system, the administrators and the account that makes it have all of them, and what is made below
has the same. A directory that a person copies to another place does not keep that. It has the
rights of the place, and at the top of a disk every account can read and change what it finds.

An account and a group are named by their number here. Their names are in the language of the
Windows.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from jobos import programs

SYSTEM, ADMINISTRATORS, OWNER = "S-1-5-18", "S-1-5-32-544", "S-1-3-4"
"""The system itself, the group of the administrators, and whoever owns a file. They have the rights
in a directory that Python makes with the mode 0o700."""

EVERYBODY = "S-1-1-0"

SECONDS = 600
"""How long `icacls` may take. It gives the rights to every file below the directory."""


def others(directory: Path) -> set[str]:
    """The accounts and groups that are granted something in this directory beside the system, the
    administrators and the account of this process. Raises `OSError` where Windows does not say."""
    return _granted(directory) - {SYSTEM, ADMINISTRATORS, OWNER, _account()}


def close(directory: Path) -> bool:
    """Leave the rights in this directory to those three alone, and so in all that has its rights
    from it. Returns whether another one had some. The directory above it is not touched.

    Raises `OSError` where it stays open, as on a disk that keeps no rights."""
    real = Path(os.path.realpath(directory))        # of a junction it is the directory that counts
    if not (found := others(real)):
        return False
    ours = [f"*{who}:(OI)(CI)F" for who in (SYSTEM, ADMINISTRATORS, _account())]
    try:
        done = subprocess.run(
            [programs.of_windows("icacls"), str(real), "/inheritance:r", "/grant:r", *ours,
             "/remove:g", *(f"*{who}" for who in sorted(found))], stdin=subprocess.DEVNULL,
            capture_output=True, encoding="utf-8", errors="replace", timeout=SECONDS,
            **programs.quiet())
    except subprocess.TimeoutExpired:
        raise OSError(f"icacls did not end within {SECONDS} seconds") from None
    if others(real):
        said = " ".join((done.stderr or done.stdout).split())
        raise OSError(said or f"icacls ended with status {done.returncode}")
    return True


def _granted(directory: Path) -> set[str]:
    """The numbers of all that are granted something in a directory."""
    import ctypes
    from ctypes import POINTER, byref, c_void_p, wintypes

    system = ctypes.WinDLL("advapi32", use_last_error=True)
    system.GetNamedSecurityInfoW.argtypes = (
        wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, c_void_p, c_void_p, POINTER(c_void_p),
        c_void_p, POINTER(c_void_p))
    system.GetNamedSecurityInfoW.restype = wintypes.DWORD
    system.GetAce.argtypes = c_void_p, wintypes.DWORD, POINTER(c_void_p)
    rights, held = c_void_p(), c_void_p()
    # A file or directory (1), and of its descriptor the list of who may do what (4).
    if error := system.GetNamedSecurityInfoW(str(directory), 1, 4, None, None, byref(rights), None,
                                             byref(held)):
        raise ctypes.WinError(error)
    try:
        if not rights:          # a disk that keeps no rights has no list, and then all is allowed
            return {EVERYBODY}
        found = set()
        # The list begins with its revision, its size and the number of its entries.
        for number in range(ctypes.cast(rights, POINTER(wintypes.WORD))[2]):
            entry = c_void_p()
            if not system.GetAce(rights, number, byref(entry)):
                raise ctypes.WinError(ctypes.get_last_error())
            # An entry begins with its kind: 0 allows, 9 does so on a condition. Behind the eight
            # signs of its head and its rights stands the number of the account.
            if ctypes.string_at(entry, 1)[0] in (0, 9):
                found.add(_written(entry.value + 8))
        return found
    finally:
        _free(held)


def listens(pipe: int) -> int:
    """The number of the process that has made a named pipe, by an open end of it."""
    import ctypes
    from ctypes import POINTER, byref, c_void_p, wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetNamedPipeServerProcessId.argtypes = c_void_p, POINTER(wintypes.ULONG)
    process = wintypes.ULONG()
    if not kernel.GetNamedPipeServerProcessId(pipe, byref(process)):
        raise ctypes.WinError(ctypes.get_last_error())
    return process.value


def is_ours(process: int) -> bool:
    """Whether the process with this number runs under the account of this one, and not as an
    administrator where this one does not. Raises `OSError` where Windows does not say, as of a
    process that has more rights than this one."""
    import ctypes
    from ctypes import c_void_p, wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = c_void_p
    kernel.OpenProcess.argtypes = wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
    kernel.CloseHandle.argtypes = (c_void_p,)
    held = kernel.OpenProcess(0x1000, False, process)       # PROCESS_QUERY_LIMITED_INFORMATION
    if not held:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        (its, more), (ours, as_much) = _token(held), _token()
    finally:
        kernel.CloseHandle(held)
    return its == ours and (as_much or not more)


def _account() -> str:
    """The number of the account under which this process runs."""
    return _token()[0]


def _token(process: int | None = None) -> tuple[str, bool]:
    """The number of the account under which a process runs, and whether it has the rights of an
    administrator. `process` is an open handle of it, and None stands for this one."""
    import ctypes
    from ctypes import POINTER, byref, c_void_p, wintypes

    system = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = c_void_p
    kernel.CloseHandle.argtypes = (c_void_p,)
    system.OpenProcessToken.argtypes = c_void_p, wintypes.DWORD, POINTER(c_void_p)
    system.GetTokenInformation.argtypes = (c_void_p, ctypes.c_int, c_void_p, wintypes.DWORD,
                                           POINTER(wintypes.DWORD))
    token, size = c_void_p(), wintypes.DWORD()
    if process is None:
        process = kernel.GetCurrentProcess()
    if not system.OpenProcessToken(process, 8, byref(token)):       # to ask it
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        # What it says of its user (1) begins with where the number stands.
        system.GetTokenInformation(token, 1, None, 0, byref(size))
        user, more = ctypes.create_string_buffer(size.value), wintypes.DWORD()
        if not system.GetTokenInformation(token, 1, user, size, byref(size)) \
                or not system.GetTokenInformation(token, 20, byref(more), 4, byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return _written(ctypes.cast(user, POINTER(c_void_p))[0]), bool(more.value)
    finally:
        kernel.CloseHandle(token)


def _written(number: int) -> str:
    """The number of an account at this address, as people write it: `S-1-5-18`."""
    import ctypes
    from ctypes import POINTER, byref, c_void_p, wintypes

    system = ctypes.WinDLL("advapi32", use_last_error=True)
    system.ConvertSidToStringSidW.argtypes = c_void_p, POINTER(c_void_p)
    text = c_void_p()
    if not system.ConvertSidToStringSidW(number, byref(text)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.cast(text, wintypes.LPWSTR).value
    finally:
        _free(text)


def _free(held) -> None:
    import ctypes

    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes, free.restype = (ctypes.c_void_p,), ctypes.c_void_p
    free(held)
