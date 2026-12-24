"""Local application-owned directories. Refuse aliases, never follow links for cleanup."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat
import time


def check_dir(path: Path, *, private=True):
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\\\"):
        raise OSError("Unsafe directory")
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("Unsafe directory")
    if private and os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise OSError("Private directory required")


def regular(path: Path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise OSError("Unsafe file")
    return info


def digest(path: Path):
    regular(path)
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


@contextmanager
def exclusive(root: Path, wait=0):
    """Advisory lock scoped to this directory, released by the OS even on termination."""
    check_dir(root)
    path = root / ".itec.lock"
    try:
        with path.open("xb") as new:
            new.write(b"0")
    except FileExistsError:
        pass
    regular(path)
    with path.open("r+b") as stream:
        if os.name == "nt":
            import msvcrt
        else:
            import fcntl
        deadline = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.025)
        yield  # close releases the lock
