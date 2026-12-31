"""Small files written so that a reader never sees half of one."""

from __future__ import annotations

import errno
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

try:
    import fcntl
except ImportError:             # on Windows
    fcntl = None

WINDOWS = os.name == "nt"

PATIENCE = 20
"""How often an action that Windows refuses is tried again, a tenth of a second apart."""

NO_ROOM = frozenset({errno.ENOSPC, errno.EDQUOT})
"""The numbers of the errors by which a system says that a disk is full, and that this account may
use no more of it."""

NOT_TAKEN = NO_ROOM | {errno.EIO}
"""Those by which it says that a disk has not taken what was to be written. Another one can say
that a file system or a volume does not know a request."""


def patiently(action: Callable[..., Any], *arguments: Any) -> Any:
    """`action(*arguments)`, tried again for two seconds while Windows refuses it.

    Windows does not replace or remove a file, and at times does not open one, while another
    program has it open: a reader of the same file, a virus scanner, the search index. That is
    over after a moment. Other systems do not refuse for this reason, so there the action runs
    once.
    """
    for _ in range(PATIENCE if WINDOWS else 0):
        try:
            return action(*arguments)
        except PermissionError:
            time.sleep(0.1)
    return action(*arguments)


def without_access_time(path: str | os.PathLike, flags: int) -> int:
    """The `opener` of an `open` that reads, and with which the system does not note when that was.

    Linux notes it of a file or a directory that has changed since the last time. On ext4 whoever
    reads waits for that until the disk has taken what was written before: 16 seconds for a file
    that was in the memory, beside a program that wrote all the time. Linux lets only the owner of a
    file do without it, so another one is opened as always. Other systems have no such flag.
    """
    if quiet := getattr(os, "O_NOATIME", 0):
        try:
            return os.open(path, flags | quiet)
        except PermissionError:
            pass
    return os.open(path, flags)


def removable(path: str | os.PathLike, flags: int) -> int:
    """The `opener` of an `open` that reads for long. Another program can remove the file meanwhile,
    or move it, and whoever has it open reads on. Windows allows that only of a file that was opened
    so, and `open` alone does not. Other systems allow it of every file, so there this one is opened
    `without_access_time`."""
    if os.name != "nt":
        return without_access_time(path, flags)
    import ctypes
    import msvcrt
    from ctypes import c_uint32, c_void_p, c_wchar_p

    create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
    create.restype = c_void_p
    create.argtypes = c_wchar_p, c_uint32, c_uint32, c_void_p, c_uint32, c_uint32, c_void_p
    # GENERIC_READ; FILE_SHARE_READ, FILE_SHARE_WRITE and FILE_SHARE_DELETE; OPEN_EXISTING;
    # FILE_ATTRIBUTE_NORMAL.
    held = create(os.fspath(path), 0x80000000, 7, None, 3, 0x80, None)
    if held in (None, c_void_p(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    return msvcrt.open_osfhandle(held, flags)


def read_text(path: Path | str, encoding: str = "utf-8", errors: str | None = None) -> str:
    """The text in a file, read `patiently` and `without_access_time`."""
    def read() -> str:
        with open(path, encoding=encoding, errors=errors, opener=without_access_time) as file:
            return file.read()

    return patiently(read)


def names(directory: Path | str) -> list[str]:
    """`os.listdir`, `without_access_time`."""
    if not hasattr(os, "O_NOATIME"):
        return os.listdir(directory)
    handle = without_access_time(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        return os.listdir(handle)
    finally:
        os.close(handle)


def remove(path: Path | str) -> bool:
    """Delete a file. False when there was none."""
    try:
        patiently(os.unlink, path)
    except FileNotFoundError:
        return False
    return True


def write_atomic(path: Path | str, data: bytes | str, private: bool = False,
                 mode: int | None = None, still: Callable[[], bool] | None = None,
                 lasting: bool = True,
                 as_of: Callable[[], float | None] | None = None) -> bool:
    """Replace `path` with `data` in one step, creating its directory if needed.

    The file has the rights that the umask leaves to a new one. A program of JobOS makes its files
    for their owner alone (`programs.close_files`), and with `private` this one is so in any
    process. `mode` gives it other rights, for a file that is not JobOS's own and keeps those it
    has. On Windows the mode bits mean nothing; there the per-user directories JobOS writes to are
    already closed to other accounts.

    `still` is for a file that another program writes too. It is asked at the last moment whether
    the file is still the one that `data` was made from. Where it says no, nothing is replaced and
    the result is False.

    Without `lasting` nobody waits until the disk has the file. That is for one that is written
    anew all the time. After a loss of power it can be empty or cut off.

    `as_of` is asked once `data` is written. It answers with the time that the file is to have as
    that of its last change, or with None where that is the present one.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")

    def put() -> bool:
        if still is not None and not still():
            os.unlink(temporary)
            return False
        os.replace(temporary, path)
        return True

    try:
        with os.fdopen(handle, "wb") as out:
            if os.name == "posix":
                if mode is None:
                    mode = 0o600 if private else 0o666 & ~_umask()
                os.fchmod(out.fileno(), mode)
            out.write(data)
            out.flush()
            if lasting:
                os.fsync(out.fileno())
        changed = as_of() if as_of is not None else None
        if changed is not None:
            os.utime(temporary, (changed, changed))
        return patiently(put)       # after the close: Windows renames no open file
    except BaseException as error:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        if isinstance(error, OSError) and error.filename is None:
            # Such as that of a write on a full disk. A command says by the path and the words of
            # the error what is in the way (`paths.refused`).
            error.filename = str(path)
        raise


def _umask() -> int:
    """The umask of this process. It can be read only by setting it, and for that moment it is the
    one that a program of JobOS has, so that no other thread makes a file that is open to others."""
    umask = os.umask(0o077)
    os.umask(umask)
    return umask


def sync(handle: int, through: bool = False) -> None:
    """Have the system write an open file, or a directory with the names in it, to the disk.

    What a program has written is in the memory of the system at first, for half a minute and
    longer, and a loss of power takes it from there. Raises `OSError` where the system does not do
    this. Windows does it for a file that is open for writing alone.

    A Mac hands the file to its drive, which can keep it in a memory of its own for a while. With
    `through` the drive has to write that to the disk as well, which takes longer. The other systems
    have it do so in any case. A volume that does not know this request is given the plain one.
    """
    if through and hasattr(fcntl, "F_FULLFSYNC"):
        try:
            fcntl.fcntl(handle, fcntl.F_FULLFSYNC)
            return
        except OSError as error:
            if error.errno in NOT_TAKEN:
                raise
    os.fsync(handle)


def write_out(path: Path | str, through: bool = False) -> None:
    """`sync` for the file at `path` as it is now. Another program can have it open and go on
    writing it. Raises `OSError` also where the file is gone."""
    with open(path, "r+b") as file:         # nothing is written to it here
        sync(file.fileno(), through)


def move(source: Path | str, target: Path | str, keep_free: int = 0) -> None:
    """Move a file to `target`, which can be on another volume. A reader never sees half of it.

    No system renames a file across volumes. It is copied there, with the time at which it was last
    written, and removed at its old place once the copy is whole and on the disk. No copy is made
    where fewer than `keep_free` bytes would stay free beside it.

    Raises `OSError` where the file cannot be moved. It is at its old place then, unless another
    program has removed it, and nothing of it is at the new one.
    """
    source, target = Path(source), Path(target)
    try:
        patiently(os.replace, source, target)
        return
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
    if not os.access(source.parent, os.W_OK):
        # A volume that is mounted for reading alone, for one. The copy would be for nothing.
        raise PermissionError(errno.EACCES, "nothing can be removed from its directory",
                              str(source))
    _copy(source, target, keep_free)
    try:
        there = remove(source)
    except OSError:
        remove(target)
        raise
    if not there:
        remove(target)      # whoever has removed the one meant the other
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(source))


def _copy(source: Path, target: Path, keep_free: int) -> None:
    """The copy that `move` makes. Raises `OSError` where the file changes meanwhile."""
    with open(source, "rb") as original:
        before = os.fstat(original.fileno())
        if shutil.disk_usage(target.parent).free - before.st_size < keep_free:
            raise OSError(errno.ENOSPC, "too little is free there for a copy from another volume",
                          str(target.parent))
        handle, temporary = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".",
                                             suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as out:
                shutil.copyfileobj(original, out)
                out.flush()
                os.fsync(out.fileno())
            os.utime(temporary, ns=(before.st_atime_ns, before.st_mtime_ns))
            after = os.stat(source)
            if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
                raise OSError(errno.EBUSY, "it is still being written", str(source))
            patiently(os.replace, temporary, target)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise


def private_dir(path: Path | str) -> Path:
    """Make sure `path` is a directory, creating what is missing for its owner alone.

    Recordings, stores and credentials live under such directories. On a computer with several
    accounts nobody else should be able to list or read them. A directory that already exists
    is left as its owner arranged it.
    """
    path = Path(path)
    missing = []
    probe = path
    while not probe.exists():
        missing.append(probe)
        probe = probe.parent
    for directory in reversed(missing):
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            pass   # made by another process in the meantime
    if not path.is_dir():
        # The system has refused nothing. A command says what is in the way by the path and the
        # words of the error (`paths.refused`).
        raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(path))
    return path


def write_json(path: Path | str, value: Any, private: bool = False, **how: Any) -> None:
    """`how` is for `write_atomic`."""
    write_atomic(path, json.dumps(value, indent=2, sort_keys=True) + "\n", private=private, **how)


def read_json(path: Path | str, default: Any = None) -> Any:
    """The file's content, or `default` when it does not exist or is not JSON. A file that
    is not text in UTF-8 is not JSON either.

    A byte order mark in front of the text is read past. Editors and shells on Windows put
    one there, and such a file holds what the person wrote.
    """
    try:
        return json.loads(read_text(path, "utf-8-sig"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return default
