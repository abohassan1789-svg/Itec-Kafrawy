"""SEC-04. Disposable PostgreSQL catalogs, including a real pre-fence client."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from threading import Barrier

import psycopg
import pytest

from app.database import migrator
from app.database.db import Database
from app.repositories.security_repository import SecurityRepository
from app.services import backup_service, permissions_sync_service as catalog
from app.services.startup_service import prepare_database
from tests.catalog_support import add_fixture_permission, pin_test_release


def extra_row():
    row = catalog.build_permission_rows()[0]
    return {**row, "target_code": "newer", "sort_order": 10000,
            "permission_code": f"{row['module_code']}.newer.{row['action_code']}"}


def snapshot(db):
    return SecurityRepository(db).list_permissions(False)


@pytest.mark.parametrize("change", ["older", "extra", "renamed"])
def test_same_schema_different_registry_fails_without_writes(temp_db, monkeypatch, change):
    assert prepare_database(temp_db).ok
    original = snapshot(temp_db)
    rows = catalog.build_permission_rows()
    if change == "older":
        rows.pop()
    elif change == "extra":
        rows.append(extra_row())
    else:
        rows[0]["action_name_ar"] += "!"
    monkeypatch.setattr(catalog, "build_permission_rows", lambda: rows)
    result = prepare_database(temp_db)
    assert not result.ok and "دليل الصلاحيات" in result.message
    with pytest.raises(migrator.MigrationError):
        catalog.PermissionsSyncService(temp_db).sync()
    assert snapshot(temp_db) == original


def test_unknown_active_code_is_not_a_retirement(temp_db):
    assert prepare_database(temp_db).ok
    add_fixture_permission(temp_db, extra_row())
    original = snapshot(temp_db)
    assert not prepare_database(temp_db).ok
    assert snapshot(temp_db) == original


def test_concurrent_sync_is_serialized_and_transaction_local(temp_db):
    gate = Barrier(2)

    def client():
        db = Database(temp_db.settings)
        try:
            gate.wait(timeout=10)
            return catalog.PermissionsSyncService(db).sync()["added"]
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(client) for _ in range(2)]
        assert sorted(f.result(timeout=30) for f in results) == [0, len(catalog.build_permission_rows())]
    original = snapshot(temp_db)
    with temp_db.atomic() as tx:
        assert catalog.PermissionsSyncService(temp_db).sync()["updated"] == 0
        assert not tx.fetch_value("SELECT current_setting('itec.catalog_pin',true)")
    with pytest.raises(psycopg.errors.RaiseException):
        temp_db.execute("UPDATE sec.permissions SET is_active=false")
    assert snapshot(temp_db) == original


def test_failed_sync_rolls_back_and_releases_guard(temp_db, monkeypatch):
    service = catalog.PermissionsSyncService(temp_db)
    upsert = service.repository.upsert_permission

    def fail(row, ex):
        upsert(row, ex=ex)
        raise RuntimeError("synthetic fault")

    with monkeypatch.context() as m:
        m.setattr(service.repository, "upsert_permission", fail)
        with pytest.raises(RuntimeError, match="synthetic fault"):
            service.sync()
    assert not snapshot(temp_db)
    assert not temp_db.fetch_value("SELECT current_setting('itec.catalog_pin',true)")
    assert service.sync()["added"] == len(catalog.build_permission_rows())


@pytest.mark.empty_db
def test_future_contract_stops_running_previous_client(temp_db, monkeypatch):
    assert prepare_database(temp_db).ok
    stale = catalog.PermissionsSyncService(temp_db)
    newer = Database(temp_db.settings)
    rows = catalog.build_permission_rows() + [extra_row()]
    try:
        pin_test_release(newer, rows)
        with monkeypatch.context() as m:
            m.setattr(catalog, "build_permission_rows", lambda: rows)
            assert prepare_database(newer).ok
        current = snapshot(newer)
        with pytest.raises(migrator.MigrationError):
            stale.sync()
        assert not prepare_database(temp_db).ok
        assert snapshot(newer) == current and current[-1]["is_active"]
    finally:
        newer.close()


# Executed in an independent interpreter with the original checkout first on sys.path.
OLD_CLIENT = """
from pathlib import Path
import sys
import app
from app.config.settings import Settings
from app.database.db import Database
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.startup_service import prepare_database
assert Path(app.__file__).resolve().parent.parent == Path.cwd()
host,port,name,user=sys.argv[1:]
assert host.startswith('/') and name.startswith('itec_test_')
db=Database(Settings(db_host=host, db_port=int(port), db_name=name, db_user=user))
assert db.fetch_value('SHOW listen_addresses') == ''
result=prepare_database(db)
print('BOOT',result.ok,result.schema_version,result.message,flush=True)
if result.ok and input()=='sync':
    try:
        PermissionsSyncService(db).sync()
    except Exception as exc:
        print('REFUSED',str(exc).splitlines()[0],flush=True)
    else:
        print('WROTE',flush=True)
db.close()
"""


@pytest.mark.empty_db
def test_released_startup_and_already_open_client(temp_db, tmp_path, monkeypatch):
    root = os.getenv("ITEC_TEST_OLD_ROOT")
    if not root:
        pytest.skip("set ITEC_TEST_OLD_ROOT to an isolated pinned 741f09b checkout")
    s = temp_db.settings
    assert s.db_host.startswith("/") and s.db_host == os.getenv("ITEC_TEST_RUNTIME_SOCKET")
    assert s.db_name.startswith("itec_test_") and temp_db.fetch_value("SHOW listen_addresses") == ""
    assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip() == (
        "741f09bba2c7cb9a2b6fee0003bce56920a356b7")
    subprocess.run(["git", "diff", "--exit-code", "HEAD", "--", "app"], cwd=root, check=True)
    args = [sys.executable, "-u", "-c", OLD_CLIENT, s.db_host, str(s.db_port), s.db_name, s.db_user]
    opts = dict(cwd=root, text=True, stdout=subprocess.PIPE, stdin=subprocess.PIPE)
    backup = backup_service.BackupService(temp_db, tmp_path)
    monkeypatch.setattr(backup_service, "BackupService", lambda *_: backup)
    with subprocess.Popen(args, **opts) as old:
        try:
            initial = old.stdout.readline()
            assert "BOOT True 78" in initial, initial
            # Reproduce the unfenced code's behavior before upgrading.
            row = extra_row()
            SecurityRepository(temp_db).upsert_permission(row)
            with subprocess.Popen(args, **opts) as other:
                out = other.communicate("exit\n", timeout=45)[0]
                assert "BOOT True 78" in out, out
            assert not snapshot(temp_db)[-1]["is_active"]
            migrated = prepare_database(temp_db)
            assert migrated.ok and migrated.schema_version == migrator.discover()[-1].version, migrated.message
            record, = backup.repository.recent()
            assert record["status"] == "success"
            assert b"permission_catalog_fence" not in Path(record["file_path"]).read_bytes()
            # A later approved release actually enables a permission absent in 741f09b.
            rows = catalog.build_permission_rows() + [row]
            pin_test_release(temp_db, rows)
            monkeypatch.setattr(catalog, "build_permission_rows", lambda: rows)
            assert prepare_database(temp_db).ok
            current = snapshot(temp_db)
            assert current[-1]["is_active"]
            stale = old.communicate("sync\n", timeout=45)[0]
            assert "REFUSED" in stale and "دليل الصلاحيات" in stale, stale
            with subprocess.Popen(args, **opts) as reboot:
                out = reboot.communicate("exit\n", timeout=45)[0]
                assert "BOOT False" in out and "0079" in out, out
            assert snapshot(temp_db) == current
            print("Old client deactivated extra code on 78. After backup and upgrade:", stale, out)
        finally:
            if old.poll() is None:
                old.kill()


@pytest.mark.empty_db
def test_concurrent_upgrade_one_backup_and_no_downgrade(temp_db, tmp_path, monkeypatch):
    scripts = migrator.discover()
    before = [m for m in scripts if m.version < 79]                  # قبل 0079 (دليل الصلاحيات)
    with monkeypatch.context() as m:
        m.setattr(migrator, "discover", lambda folder=None: before)
        migrator.migrate(temp_db)
    assert migrator.current_version(temp_db) == 78
    attempts = []

    def unavailable(job):
        raise RuntimeError("backup failed")

    assert not prepare_database(temp_db, backup_runner=unavailable).ok
    assert migrator.current_version(temp_db) == 78
    backup = backup_service.BackupService(temp_db, tmp_path)
    monkeypatch.setattr(backup_service, "BackupService", lambda *_: backup)
    gate = Barrier(2)

    def upgrade():
        db = Database(temp_db.settings)
        try:
            gate.wait(timeout=10)
            result = prepare_database(db, backup_runner=lambda job: attempts.append(job()))
            assert result.ok, result.message
            return result.applied_now
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(upgrade) for _ in range(2)]
        assert sorted(len(job.result(timeout=60)) for job in jobs) == [0, len(scripts) - len(before)]
    assert len(attempts) == 1 and attempts[0].success
    assert temp_db.fetch_value("SELECT count(*) FROM sec.app_users") == 1
    assert len(snapshot(temp_db)) == len(catalog.build_permission_rows())
    assert migrator.current_version(temp_db) == scripts[-1].version
