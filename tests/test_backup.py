import os
from dataclasses import replace
from pathlib import Path
import subprocess

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from app.database import migrator
from app.security.session import SESSION
from app.services import backup_service as backups
from app.services.backup_service import BackupService
from app.services.errors import BusinessError, PermissionDenied
from app.ui.common import messages
from app.ui.screens import backup_screen
from tests.conftest import _create, _drop, _new_name

MARK = b"-- PostgreSQL database dump complete"


@pytest.fixture
def service(temp_db, tmp_path):
    SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())
    try:
        yield BackupService(temp_db, tmp_path)
    finally:
        SESSION.clear()


def stub(monkeypatch, content=MARK):
    def run(cmd, **kw):
        kw["stdout"].write(content)
        return subprocess.CompletedProcess(cmd, 0, stderr=b"")
    monkeypatch.setattr(backups, "pg_tool", lambda: "pg_dump")
    monkeypatch.setattr(backups.subprocess, "run", run)


def test_complete_restore(service, temp_db, tmp_path):
    if os.name != "nt" and not __import__("shutil").which("pg_dump"):
        pytest.skip("PostgreSQL client tools required")
    temp_db.execute("INSERT INTO party.customers(code,name_ar,group_id,currency_code) "
                    "SELECT '999', 'عميل اختبار النسخ', id, 'EGP' FROM party.customer_groups WHERE is_system LIMIT 1")
    service.set_backup_dir(tmp_path / "نسخ احتياطية")
    result = service.automatic("startup")
    assert result.success, result.error_message
    name = _new_name()
    settings = temp_db.settings
    _create(settings, name)
    try:
        from app.database.db import Database
        dest = Database(replace(settings, db_name=name))
        assert name != settings.db_name and name.startswith("itec_test_")
        restore = subprocess.run([backups.pg_tool("psql"), "-X", "-w", "-P", "pager=off", "-v", "ON_ERROR_STOP=1",
                                  "--single-transaction", "-f", str(result.path)],
                                 env=backups.pg_environment(dest.settings), stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE, timeout=180)
        assert restore.returncode == 0, restore.stderr[-500:]
        assert dest.fetch_value("SELECT name_ar FROM party.customers WHERE code='999'") == "عميل اختبار النسخ"
        assert migrator.applied(dest) == migrator.applied(temp_db)
    finally:
        dest.close()
        _drop(settings, name)


def test_settings_frequency_and_retention(service, temp_db, tmp_path, monkeypatch):
    stub(monkeypatch)
    assert service.automatic("startup") is None
    folder = tmp_path / "SQL"
    service.set_backup_dir(folder)
    other = folder / "other.sql"
    other.write_text("keep")
    manual = service.manual()
    upgrade = service.before_upgrade()
    service.save_settings(dict(backup_on_startup=True, backup_on_shutdown=True, max_backups=2))
    second = BackupService(temp_db, tmp_path)
    a, b, c = [second.automatic(k) for k in ("startup", "startup", "shutdown")]
    assert not a.path.exists() and b.path.exists() and c.path.exists()
    assert len({x.file_name for x in (a, b, c)}) == 3
    assert manual.path.exists() and upgrade.path.exists() and other.exists()
    second.save_settings(dict(backup_on_startup=False, backup_on_shutdown=True, max_backups=0))
    assert service.automatic("startup") is None
    assert service.automatic("shutdown", "operator").success and b.path.exists()
    assert service.list_backups()[0]["created_by_name"] == "operator"
    service.delete_backup(service.list_backups()[0]["id"])
    assert other.exists()


def test_failure_does_not_publish_or_expose_password(service, monkeypatch, tmp_path):
    service.set_backup_dir(tmp_path)
    service.settings = replace(service.settings, db_password="fake-db-password")
    def fail(cmd, **kwargs):
        assert service.settings.db_password not in str(cmd)
        assert kwargs["env"]["PGPASSWORD"] == service.settings.db_password
        kwargs["stdout"].write(b"partial")
        return subprocess.CompletedProcess(cmd, 1, stderr=b"failed fake-db-password")
    monkeypatch.setattr(backups, "pg_tool", lambda: "pg_dump")
    monkeypatch.setattr(backups.subprocess, "run", fail)
    assert not service.automatic("shutdown").success
    assert "fake-db-password" not in str(service.list_backups())
    stub(monkeypatch, b"incomplete")
    with pytest.raises(BusinessError):
        service.before_upgrade()
    assert not list(tmp_path.glob("*.partial")) and not list(tmp_path.glob("*.sql"))
    assert all(r["status"] == "failed" for r in service.list_backups())


def test_permissions_and_unrelated_files(service, tmp_path, monkeypatch):
    stub(monkeypatch)
    service.set_backup_dir(tmp_path)
    path = tmp_path / "old.sql"
    path.write_bytes(MARK)
    service.repository.record("manual", path, "", "")
    with pytest.raises(BusinessError):
        service.delete_backup(service.list_backups()[0]["id"])
    assert path.exists()
    SESSION.start({"id": 2}, {"sys.backup.view"})
    assert service.list_backups()
    for func in [service.manual, lambda: service.set_backup_dir(tmp_path), lambda: service.delete_backup(1),
                 lambda: service.save_settings({})]:
        with pytest.raises(PermissionDenied):
            func()


@pytest.mark.empty_db
def test_migration_guard(temp_db, tmp_path):
    calls = []
    def fail():
        calls.append(1)
        raise BusinessError("full disk")
    (tmp_path/"0001_old.sql").write_text("CREATE TABLE core.original (id int)")
    migrator.migrate(temp_db, tmp_path, before_upgrade=fail)
    assert not calls
    (tmp_path/"0002_new.sql").write_text("ALTER TABLE core.original ADD COLUMN note text")
    with pytest.raises(BusinessError):
        migrator.migrate(temp_db, tmp_path, before_upgrade=fail)
    assert migrator.current_version(temp_db) == 1
    migrator.migrate(temp_db, tmp_path, before_upgrade=lambda: calls.append(2))
    migrator.migrate(temp_db, tmp_path, before_upgrade=fail)
    assert calls == [1, 2]


def test_backup_screen(service, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    stub(monkeypatch)
    monkeypatch.setattr(messages, "ask_yes_no", lambda *_: True)
    monkeypatch.setattr(messages, "info", lambda *_: None)
    monkeypatch.setattr(backup_screen, "pick_backup_dir", lambda *_: str(tmp_path))
    assert backup_screen.ask_backup_dir_first_time(service)
    assert not backup_screen.ask_backup_dir_first_time(service)
    screen = backup_screen.BackupManagementScreen(service)
    screen.show()
    app.processEvents()
    screen.backup_button.click()
    assert screen.table.rowCount() == 1 and len(list(tmp_path.glob("*.sql"))) == 1
    screen.shutdown_checkbox.setChecked(False)
    screen.save_settings_button.click()
    assert service.automatic("shutdown") is None
    screen.close()
    screen.deleteLater()
    app.processEvents()


def test_decline_and_later_enable(service, monkeypatch, tmp_path):
    monkeypatch.setattr(messages, "ask_yes_no", lambda *_: False)
    assert not backup_screen.ask_backup_dir_first_time(service)
    assert not service.get_settings()["backup_on_startup"]
    assert not service.automatic("shutdown")
    service.set_backup_dir(tmp_path)
    assert service.get_settings()["backup_on_startup"] and service.get_settings()["backup_on_shutdown"]


def test_launch_and_logout(service, temp_db, tmp_path, monkeypatch):
    from PySide6.QtCore import QTimer
    from app import main
    from app.database import db
    from app.ui import main_window
    from app.ui.screens import connection_screen, login_screen
    from app.ui.common import backup_notice
    from app.services.auth_service import AuthService

    app = QApplication.instance() or QApplication([])
    service.set_backup_dir(tmp_path / "مجلد التجربة")
    monkeypatch.setattr(main, "setup_logging", lambda *_: None)
    monkeypatch.setattr(main, "get_settings", lambda: temp_db.settings)
    monkeypatch.setattr(db, "get_db", lambda: temp_db)
    monkeypatch.setattr(db, "reset_db", lambda: None)
    monkeypatch.setattr(db, "get_settings", lambda: temp_db.settings)
    monkeypatch.setattr(backups, "BackupService", lambda *_: service)
    monkeypatch.setattr(connection_screen, "ensure_connection", lambda: True)
    SESSION.clear()

    def login(self):
        SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())
        return login_screen.LoginWindow.Accepted

    monkeypatch.setattr(login_screen.LoginWindow, "exec", login)
    monkeypatch.setattr(main_window, "_info", lambda *_: None)
    monkeypatch.setattr(main_window.MainWindow, "confirm_logout", lambda self: True)
    monkeypatch.setattr(main_window, "year_closing_alert", lambda: None)
    monkeypatch.setattr(AuthService, "logout", lambda self: SESSION.clear())
    errors = []
    monkeypatch.setattr(backup_notice.QMessageBox, "critical", lambda *args: pytest.fail(str(args[-1])))
    monkeypatch.setattr(backup_notice.QMessageBox, "warning", lambda *args: errors.append(args[-1]))
    show = main_window.MainWindow.showMaximized

    def close_window(self):
        show(self)
        QTimer.singleShot(80, self.request_logout)
        QTimer.singleShot(5000, self, app.quit)

    monkeypatch.setattr(main_window.MainWindow, "showMaximized", close_window)
    preload = []
    monkeypatch.setattr("app.ui.common.print_preload.start", lambda window: preload.append(window.isVisible()))
    assert main.run_app() == 0
    assert preload == [True]                          # مكتبة الطباعة بعد ما الواجهة تظهر
    assert not errors
    logs = service.repository.recent()
    assert [r["backup_type"] for r in logs] == ["shutdown", "startup"]
    assert logs[0]["created_by_name"] == "admin"
    assert all(Path(r["file_path"]).read_bytes().count(MARK) == 1 for r in logs)

def test_unreachable_folder_preserves_previous_backup(service, tmp_path, monkeypatch):
    stub(monkeypatch)
    folder = tmp_path / "share"
    service.set_backup_dir(folder)
    good = service.automatic("startup")
    unavailable = tmp_path / "offline"
    folder.rename(unavailable)
    failed = service.automatic("shutdown")
    assert not failed.success and not folder.exists()
    assert (unavailable / good.file_name).exists()
    with pytest.raises(BusinessError):
        service.before_upgrade()


def test_two_concurrent_exports(service, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    barrier = Barrier(2)

    def both(settings, path):
        path.write_bytes(MARK)
        barrier.wait(10)

    service.set_backup_dir(tmp_path)
    monkeypatch.setattr(backups, "dump", both)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(service.automatic, ["startup", "startup"]))
    assert all(r.success and r.path.is_file() for r in results)
    assert results[0].path != results[1].path
    assert len(service.list_backups()) == 2


def test_upgrade_preflight_uses_real_backup(temp_db, tmp_path, monkeypatch):
    SESSION.clear()
    from app.services.startup_service import prepare_database
    # Keep the already deployed scripts intact and simulate a new additive release in the test only.
    scripts = migrator.discover()
    last = scripts[-1].version
    path = tmp_path / f"{last + 1:04d}_example.sql"
    path.write_text("ALTER TABLE party.customers ADD COLUMN backup_note text", encoding="utf8")
    scripts.append(migrator.Migration(last + 1, "example", path))
    monkeypatch.setattr(migrator, "discover", lambda folder=None: scripts)
    backup = BackupService(temp_db, tmp_path)
    monkeypatch.setattr(backups, "BackupService", lambda *_: backup)
    original_dump = backups.dump

    def fail(*args):
        raise BusinessError("unavailable")
    monkeypatch.setattr(backups, "dump", fail)
    result = prepare_database(temp_db)
    assert not result.ok and "unavailable" in result.message and migrator.current_version(temp_db) == last
    monkeypatch.setattr(backups, "dump", original_dump)
    result = prepare_database(temp_db)
    assert result.ok and result.schema_version == last + 1
    records = backup.repository.recent()
    assert [r["status"] for r in records] == ["success", "failed"]
    raw = Path(records[0]["file_path"]).read_bytes()
    assert MARK in raw and b"backup_note" not in raw
    assert prepare_database(temp_db).ok and len(backup.repository.recent()) == 2
