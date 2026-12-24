"""Opt-in, single-source SQL backup vault. Never uses the workstation backup history."""
from dataclasses import replace
import json
import os
import hashlib
import re
import subprocess
import time
from uuid import uuid4

from app.database.db import Database
from app.repositories import runtime_repository, server_backup_repository as repo
from app.services import backup_service as pg
from app.services.errors import BusinessError
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.private_storage import check_dir, digest, exclusive, regular
from app.services.startup_service import check_runtime

INDEX = ".itec-server-v1.json"
NAME = r"[A-Za-z_][A-Za-z0-9_]{0,62}"


def _require(ok):
    if not ok:
        raise BusinessError("تعذّر تأكيد هوية القاعدة أو سلامة مخزن النسخ.")


def _endpoint(settings, expected):
    host = settings.db_host
    _require(re.fullmatch(NAME, expected) and settings.db_name == expected
             and re.fullmatch(NAME, settings.db_user) and not settings.password_issue
             and not settings.profile().validate())
    _require(host in ("127.0.0.1", "::1") or
             (os.name != "nt" and host.startswith("/") and "," not in host))
    # libpq must not redirect the Python connection independently of pg_dump/psql.
    _require(not any(key.upper().startswith("PG") for key in os.environ))
    return [host, settings.db_port, settings.db_user, expected]


class _LocalDatabase(Database):
    def connect_kwargs(self):
        return dict(super().connect_kwargs(), passfile=pg.NO_PASSFILE)


def _identity(db):
    actual = repo.identity(db)
    s = db.settings
    _require(actual and (actual["name"], actual["role"], actual["port"]) == (s.db_name, s.db_user, s.db_port))
    return actual["oid"]


def _read(root, expected):
    path = root / INDEX
    _require(regular(path).st_size <= 16 * 1024 * 1024)
    state = json.loads(path.read_bytes())
    _require(state["format"] == 1 and state["source"][-1] == expected and re.fullmatch(NAME, expected))
    seen = set()
    for row in state["copies"]:
        name = row["name"]
        _require(re.fullmatch(r"itec-server-[a-f0-9]{32}\.sql", name) and name not in seen
                 and re.fullmatch(r"[a-f0-9]{64}", row["sha256"]))
        seen.add(name)
    return state


def _write(root, state):
    pending = root / (".state-" + uuid4().hex)
    with pending.open("xb") as handle:
        handle.write(json.dumps(state, sort_keys=True).encode())
        handle.flush()
        os.fsync(handle.fileno())
    pending.replace(root / INDEX)


def initialize(root, settings, expected):
    """Explicit enrollment. Only create a NEW directory beneath a protected parent."""
    source = _endpoint(settings, expected)
    _require(expected.lower() not in ("postgres", "template0", "template1"))
    _require(root.name not in ("", ".."))
    check_dir(root.parent, private=False)
    db = _LocalDatabase(settings)
    try:
        oid = _identity(db)
        root.mkdir(mode=0o700)
        with exclusive(root):
            _write(root, dict(format=1, source=source, oid=oid, status="empty", copies=[]))
    finally:
        db.close()


def _verified(root, row, *, original=False):
    path = root / row["name"]
    info = regular(path)
    _require(info.st_size == row["bytes"] and (not original or [info.st_dev, info.st_ino] == row["file_id"]))
    _require(digest(path) == row["sha256"])
    return path


def _prune(root, state, keep):
    # Validate the entire deletion set first. Never glob or follow paths from a workstation log.
    copies = state["copies"]
    if not keep or len(copies) <= keep:
        return
    for row in copies:
        _verified(root, row, original=True)
    for row in reversed(copies[keep:]):
        path = root / row["name"]
        info = regular(path)
        _require([info.st_dev, info.st_ino] == row["file_id"])
        copies.pop()
        _write(root, state)  # interrupted removal leaves an untracked file, never a missing active backup
        try:
            path.unlink()
        except OSError:
            copies.append(row)
            raise


def _lock(root):
    check_dir(root)
    regular(root / INDEX)
    return exclusive(root)


def run(root, settings, expected, *, keep=None):
    source = _endpoint(settings, expected)
    _require(keep is None or type(keep) is int and keep >= 1)
    with _lock(root):
        state = _read(root, expected)
        _require(state["source"] == source)
        state["status"] = "running"
        _write(root, state)
        db = _LocalDatabase(settings)
        output = root / ("itec-server-" + uuid4().hex + ".sql")
        partial = output.with_suffix(".partial")
        try:
            _require(_identity(db) == state["oid"])
            if settings.runtime_only:
                check_runtime(db, runtime_repository.role_status(db))
            with db.atomic() as tx:
                captured = time.time()
                schema = repo.begin_snapshot(tx)
                PermissionsSyncService(db).verify_runtime(tx)
                snapshot = repo.export_snapshot(tx)
                proof = repo.evidence(tx)
                _require(not os.path.lexists(partial))
                try:
                    pg.dump(settings, partial, snapshot=snapshot)
                except FileExistsError:
                    raise
                except Exception:
                    if os.path.lexists(partial):
                        regular(partial)
                        partial.unlink()
                    raise
            checksum = digest(partial)
            _require(not os.path.lexists(output))
            partial.rename(output)
            info = regular(output)
            row = dict(name=output.name, created=captured, bytes=info.st_size, sha256=checksum,
                       file_id=[info.st_dev, info.st_ino], schema=schema, proof=proof)
            state["copies"].insert(0, row)
            _write(root, state)
            _prune(root, state, keep)
            state["status"] = "ok"
            _write(root, state)
            return output
        except Exception:
            state["status"] = "failed"
            _write(root, state)
            raise
        finally:
            db.close()


def health(root, expected, *, max_hours):
    with _lock(root):
        state = _read(root, expected)
        _require(state["status"] == "ok" and state["copies"])
        row = state["copies"][0]
        age = time.time() - row["created"]
        _require(max_hours > 0 and 0 <= age <= max_hours * 3600)
        _verified(root, row, original=True)
        return dict(age_seconds=int(age), copies=len(state["copies"]), bytes=row["bytes"], schema=row["schema"])


def drill(root, maintenance, expected, target):
    """Operator-only on an isolated host with trusted SQL. Restore only into a newly created database."""
    _endpoint(maintenance, "postgres")
    _require(not maintenance.runtime_only and re.fullmatch(r"itec_test_restore_[a-z0-9_]{1,40}", target)
             and target.casefold() != expected.casefold())
    with _lock(root):
        state = _read(root, expected)
        _require(state["copies"])
        row = state["copies"][0]
        path = root / row["name"]
        _require(regular(path).st_size == row["bytes"])
        admin = _LocalDatabase(maintenance)
        restored = _LocalDatabase(replace(maintenance, db_name=target))
        try:
            _identity(admin)
            with path.open("rb") as source:
                _require(hashlib.file_digest(source, "sha256").hexdigest() == row["sha256"])
                source.seek(0)
                repo.create_drill(admin, target)
                oid = _identity(restored)
                process = subprocess.run([pg.pg_tool("psql"), "-X", "-w", "-v", "ON_ERROR_STOP=1",
                                          "--single-transaction", "-f", "-"],
                                         stdin=source, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         env=pg.pg_environment(restored.settings, isolated=True), timeout=7200)
            _require(process.returncode == 0 and _identity(restored) == oid)
            with restored.atomic() as tx:
                schema = repo.begin_snapshot(tx)
                PermissionsSyncService(restored).verify_runtime(tx)
                _require(schema == row["schema"] and repo.evidence(tx) == row["proof"])
            return dict(target=target, schema=schema, verified=True)
        finally:
            admin.close()
            restored.close()
