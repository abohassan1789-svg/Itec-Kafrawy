"""Disposable, immutable-to-ITEC viewer copies. Never clean user-selected paths."""
import hashlib
import json
import os
from pathlib import Path
import re
import time
from types import SimpleNamespace
from uuid import uuid4

from app.services.errors import BusinessError
from app.services.private_storage import check_dir, digest, exclusive, regular

TTL = 24 * 3600
MAX_COPIES = 128
MAX_BYTES = 256 * 1024 * 1024
GRACE = 120  # seconds a new copy is left alone when space runs out


def _root():
    # Never reuse the old shared TEMP/ITEC_attachments hierarchy.
    base = Path(os.environ["LOCALAPPDATA"]) if os.name == "nt" else Path.home()
    check_dir(base, private=False)
    root = base / ".itec-previews-v1"
    root.mkdir(mode=0o700, exist_ok=True)
    check_dir(root)
    return root


def _safe(name):
    return (isinstance(name, str) and name.casefold() not in ("", ".", "..", ".preview")
            and not re.search(r'[\\/:*?"<>|\x00-\x1f]', name) and name.rstrip(" .") == name)


def _identity(info):
    # Unix ctime detects replacement even when mtime is restored and inode reused.
    # On Windows include the creation timestamp separately from last write.
    if not info.st_ino:
        raise OSError("Unknown file identity")
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None),
            info.st_ctime_ns, info.st_mtime_ns, info.st_size]


def _matches(path, identity, checksum):
    check_dir(path.parent)
    if _identity(regular(path)) != identity or digest(path) != checksum:
        return False
    check_dir(path.parent)
    return _identity(regular(path)) == identity


def _copy(folder):
    """Describe a copy this program made, or None when its marker is not trustworthy."""
    check_dir(folder)
    marker = folder / ".preview"
    marker_id = _identity(regular(marker))
    if marker_id[-1] > 2048:
        return None
    raw = marker.read_bytes()
    meta = json.loads(raw)
    name = meta["name"]
    if (meta["slot"] != folder.name or not _safe(name)
            or type(meta["created"]) not in (float, int) or not 0 < meta["created"] <= time.time()):
        return None
    path = folder / name
    info = regular(path)
    return SimpleNamespace(folder=folder, path=path, size=info.st_size, created=meta["created"],
                           touched=max(info.st_mtime, meta["created"]), identity=meta.get("identity"),
                           checksum=meta.get("sha256"), marker=marker, marker_id=marker_id,
                           marker_checksum=hashlib.sha256(raw).hexdigest())


def _discard(copy):
    """Delete one untouched copy. Returns the bytes and the folders actually removed."""
    freed = 0
    try:
        if not _matches(copy.path, copy.identity, copy.checksum):
            return 0, 0
        copy.path.unlink()  # a locked viewer copy stays intact for the next sweep
        freed = copy.size
        if not _matches(copy.marker, copy.marker_id, copy.marker_checksum):
            return freed, 0
        copy.marker.unlink()
        copy.folder.rmdir()  # never recurse into a directory with unexpected files
        return freed, 1
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return freed, 0


def _sweep(root):
    """Drop expired copies. Returns how many folders and bytes remain, and the copies that are still ours."""
    count = size = 0
    kept = []
    for folder in root.iterdir():
        if not re.fullmatch(r"view-[a-f0-9]{32}", folder.name):
            continue
        count += 1
        try:
            copy = _copy(folder)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            continue
        if copy is None:
            continue
        size += copy.size
        if time.time() - copy.touched < TTL:
            kept.append(copy)
            continue
        freed, removed = _discard(copy)
        size, count = size - freed, count - removed
    return count, size, kept


def _in_use(path):
    """True while any program holds the file, even one that would let us delete it under its feet."""
    if os.name != "nt":
        return False  # unlink never takes the content away from a program that has the file open
    import _winapi

    try:
        _winapi.CloseHandle(_winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0))
    except OSError:
        return True
    return False


def _make_room(count, size, kept, incoming):
    """The space is full: drop the oldest closed, unmodified copies, and only as many as the new one needs."""
    if incoming > MAX_BYTES:
        return count, size
    for copy in sorted(kept, key=lambda c: c.created):
        if count < MAX_COPIES and size + incoming <= MAX_BYTES:
            break
        # A viewer that is still starting has not locked its file yet.
        if time.time() - copy.touched < GRACE or _in_use(copy.path):
            continue
        freed, removed = _discard(copy)
        size, count = size - freed, count - removed
    return count, size


def cleanup():
    try:
        root = _root()
        with exclusive(root):
            _sweep(root)
    except (OSError, KeyError, RuntimeError):
        pass  # busy, unavailable or untrusted directory, retry on the next tick


def create(name, data, expected, authorize):
    """Each open gets its own directory, including concurrent opens of the same attachment."""
    if not _safe(name):
        raise BusinessError("اسم المرفق غير صالح.")
    try:
        root = _root()
        with exclusive(root, wait=3):
            count, size = _make_room(*_sweep(root), len(data))
            if count >= MAX_COPIES or size + len(data) > MAX_BYTES:
                raise BusinessError("مساحة معاينة المرفقات ممتلئة. اقفل الملفات المفتوحة أو استخدم «حفظ نسخة».")
            folder = root / ("view-" + uuid4().hex)
            folder.mkdir(mode=0o700)
            path, marker = folder / name, folder / ".preview"
            created = []
            try:
                with path.open("xb") as output:
                    opened = regular(path)
                    output.write(data)
                info = regular(path)
                if not os.path.samestat(opened, info):
                    raise OSError("Preview replaced")
                identity = _identity(info)
                created.append((path, identity, expected))
                raw = json.dumps(dict(slot=folder.name, created=time.time(), name=name,
                                      identity=identity, sha256=expected)).encode()
                with marker.open("xb") as out:
                    out.write(raw)
                created.append((marker, _identity(regular(marker)), hashlib.sha256(raw).hexdigest()))
                authorize()
                if not _matches(path, identity, expected):
                    raise BusinessError("تعذّر التحقق من سلامة نسخة المرفق.")
                return path
            except Exception:
                try:
                    for owned, original, checksum in created:
                        if not _matches(owned, original, checksum):
                            break
                        owned.unlink()
                    folder.rmdir()
                except OSError:
                    pass  # locked or replaced, never remove an unrecognized file
                raise
    except (OSError, KeyError, RuntimeError):
        raise BusinessError("تعذّر تجهيز معاينة آمنة للمرفق. راجع مساحة التخزين وصلاحيات المجلد.") from None
