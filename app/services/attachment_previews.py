"""Disposable, immutable-to-ITEC viewer copies. Never clean user-selected paths."""
import hashlib
import json
import os
from pathlib import Path
import re
import time
from uuid import uuid4

from app.services.errors import BusinessError
from app.services.private_storage import check_dir, digest, exclusive, regular

TTL = 24 * 3600
MAX_COPIES = 128
MAX_BYTES = 256 * 1024 * 1024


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


def _sweep(root):
    count = size = 0
    for folder in root.iterdir():
        if not re.fullmatch(r"view-[a-f0-9]{32}", folder.name):
            continue
        count += 1
        try:
            check_dir(folder)
            marker = folder / ".preview"
            marker_id = _identity(regular(marker))
            if marker_id[-1] > 2048:
                continue
            raw = marker.read_bytes()
            meta = json.loads(raw)
            name = meta["name"]
            if (meta["slot"] != folder.name or not _safe(name)
                    or type(meta["created"]) not in (float, int) or not 0 < meta["created"] <= time.time()):
                continue
            path = folder / name
            info = regular(path)
            size += info.st_size
            if (time.time() - max(info.st_mtime, meta["created"]) < TTL
                    or not _matches(path, meta["identity"], meta["sha256"])):
                continue
            path.unlink()  # a locked viewer copy stays intact for the next sweep
            size -= info.st_size
            if not _matches(marker, marker_id, hashlib.sha256(raw).hexdigest()):
                continue
            marker.unlink()
            folder.rmdir()  # never recurse into a directory with unexpected files
            count -= 1
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            continue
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
            count, size = _sweep(root)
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
