from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat

import pytest

from app.services import attachment_previews as views
from app.services.errors import BusinessError, PermissionDenied
from app.services.fixed_asset_attachment_service import FixedAssetAttachmentService, file_hash, PermissionService


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


def alias(path, target, folder):
    """رابط لـ ``target``: ويندوز من غير صلاحية مدير بيمنع symlink ← junction لـ ``folder`` (أي مستخدم يقدر يعمله)."""
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        if os.name != "nt":
            raise
        import _winapi
        _winapi.CreateJunction(str(folder), str(path))


def is_alias(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def create(name="file.pdf"):
    return views.create(name, b"good", file_hash(b"good"), lambda: None)


def test_same_size_changed_and_corrupt_source(monkeypatch, tmp_path):
    from types import SimpleNamespace
    service = FixedAssetAttachmentService(SimpleNamespace(settings=object()))
    row = dict(file_name="car.PNG", file_ext="png", file_data=b"good", file_size=4, file_hash=file_hash(b"good"))
    monkeypatch.setattr(service, "payload", lambda _: row)
    monkeypatch.setattr(PermissionService, "require", lambda *a, **kw: None)
    old = service.temp_copy(1)
    old.write_bytes(b"evil")
    fresh = service.temp_copy(1)
    assert fresh != old and fresh.name == "car.PNG" and fresh.read_bytes() == b"good"
    row["file_data"] = b"evil"
    with pytest.raises(BusinessError):
        service.temp_copy(1)
    row.update(file_name="CON.PNG", file_hash=file_hash(b"evil"))
    assert service.temp_copy(1).name == "attachment.png"


def test_concurrent_open_and_limits(monkeypatch):
    with ThreadPoolExecutor(6) as pool:
        paths = list(pool.map(create, ["a.pdf"] * 10))
    assert len(set(paths)) == 10 and all(p.read_bytes() == b"good" for p in paths)
    monkeypatch.setattr(views, "MAX_COPIES", 10)
    with pytest.raises(BusinessError):
        create()
    monkeypatch.setattr(views, "MAX_COPIES", 20)
    monkeypatch.setattr(views, "MAX_BYTES", 43)
    with pytest.raises(BusinessError):
        create()
    assert all(p.exists() for p in paths)


def test_locked_viewer_retry_and_user_copy(monkeypatch, tmp_path):
    outside = tmp_path / "file.pdf"
    outside.write_bytes(b"good")
    path = create()
    views.cleanup()
    assert path.exists()
    real = Path.unlink
    monkeypatch.setattr(views, "TTL", 0)
    with monkeypatch.context() as patch:
        def locked(p, *args, **kw):
            if p == path:
                raise PermissionError
            return real(p, *args, **kw)
        patch.setattr(Path, "unlink", locked)
        views.cleanup()
        assert path.exists()
    views.cleanup()
    assert not path.parent.exists() and outside.read_bytes() == b"good"


def test_links_swaps_and_traversal(monkeypatch, tmp_path):
    outside = tmp_path / "source"
    outside.write_bytes(b"source")
    link, hard, moved, forged = (create() for _ in range(4))
    link.unlink()
    hard.unlink()
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "inside").write_bytes(b"inside")
    alias(link, outside, folder)
    os.link(outside, hard)
    moved.rename(tmp_path / "old")
    moved.write_bytes(b"user")
    marker = forged.parent / ".preview"
    meta = json.loads(marker.read_bytes())
    meta["name"] = "../../source"
    marker.write_text(json.dumps(meta))
    monkeypatch.setattr(views, "TTL", 0)
    views.cleanup()
    assert outside.read_bytes() == b"source" and is_alias(link) and hard.exists()
    assert (folder / "inside").read_bytes() == b"inside"
    assert moved.read_bytes() == b"user" and forged.exists()
    for name in ("../x", "c:stream", ".preview", str(outside)):
        with pytest.raises(BusinessError):
            create(name)


def test_refuse_alias(tmp_path):
    alias(tmp_path / ".itec-previews-v1", tmp_path, tmp_path)
    views.cleanup()
    with pytest.raises(BusinessError):
        create()
    assert not (tmp_path / ".itec.lock").exists()


def test_no_copy_after_denial_or_readback_failure(monkeypatch):
    def deny():
        raise PermissionDenied
    with pytest.raises(PermissionDenied):
        views.create("x.pdf", b"good", file_hash(b"good"), deny)
    real = views.digest
    first = [True]
    monkeypatch.setattr(views, "digest", lambda path: "" if first and first.pop() else real(path))
    with pytest.raises(BusinessError):
        create()
    assert not list(views._root().glob("view-*"))


@pytest.mark.parametrize("replacement", [b"evil", b"good"])
def test_unlink_recreate_stale_path(monkeypatch, replacement):
    import time
    path = create()
    original = path.stat()
    time.sleep(.02)
    path.unlink()
    path.write_bytes(replacement)
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    print("same inode:", path.stat().st_ino == original.st_ino)
    future = time.time() + 25 * 3600
    monkeypatch.setattr(views.time, "time", lambda: future)
    views.cleanup()
    assert path.read_bytes() == replacement


def test_cleanup_checks_bytes_even_when_metadata_matches(monkeypatch):
    path = create()
    path.write_bytes(b"evil")
    monkeypatch.setattr(views, "TTL", 0)
    # Model a filesystem returning identical timestamps and file ID.
    marker = json.loads((path.parent / ".preview").read_bytes())
    monkeypatch.setattr(views, "_identity", lambda info: marker["identity"])
    views.cleanup()
    assert path.read_bytes() == b"evil"


def test_failed_open_cleanup_keeps_substitution():
    def swap_then_deny():
        path, = views._root().glob("view-*/x.pdf")
        path.unlink()
        path.write_bytes(b"evil")
        raise PermissionDenied

    with pytest.raises(PermissionDenied):
        views.create("x.pdf", b"good", file_hash(b"good"), swap_then_deny)
    remaining, = views._root().glob("view-*/x.pdf")
    assert remaining.read_bytes() == b"evil"
