import pytest

from app.database import migrator
from app.services.startup_service import prepare_database


def test_startup_rejects_newer_schema(temp_db):
    temp_db.execute("INSERT INTO core.schema_migrations(version,name,checksum) VALUES (9999,'future',repeat('a',64))")
    assert not prepare_database(temp_db).ok


def test_startup_rejects_edited_history(temp_db):
    temp_db.execute("UPDATE core.schema_migrations SET checksum=repeat('b',64) WHERE version=1")
    assert not prepare_database(temp_db).ok


@pytest.mark.empty_db
def test_additive_upgrade_and_failure(temp_db, tmp_path):
    def script(name, sql):
        (tmp_path / name).write_text(sql, encoding="utf8")
    script("0001_original.sql", "CREATE TABLE core.clients(id int primary key, name text)")
    migrator.migrate(temp_db, tmp_path)
    temp_db.execute("INSERT INTO core.clients VALUES (1, 'عميل تجريبي')")
    script("0002_add.sql", "ALTER TABLE core.clients ADD COLUMN notes text")
    migrator.migrate(temp_db, tmp_path)
    assert not migrator.migrate(temp_db, tmp_path)
    script("0003_failed.sql", "UPDATE core.clients SET name='x'; SELECT 1/0")
    with pytest.raises(migrator.MigrationError):
        migrator.migrate(temp_db, tmp_path)
    assert migrator.current_version(temp_db) == 2
    assert temp_db.fetch_one("SELECT name, notes FROM core.clients") == {"name": "عميل تجريبي", "notes": None}


def test_frozen_catalog_rejects_missing_modified_or_extra_files(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    path = tmp_path / "0001_original.sql"
    path.write_text("SELECT 1", encoding="utf8")
    expected = {path.name: migrator.discover(tmp_path)[0].checksum}
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setitem(sys.modules, "itec_release", SimpleNamespace(MIGRATIONS=expected))
    assert len(migrator.discover(tmp_path)) == 1
    path.write_text("SELECT 2", encoding="utf8")
    with pytest.raises(migrator.MigrationError):
        migrator.discover(tmp_path)
    path.unlink()
    with pytest.raises(migrator.MigrationError):
        migrator.discover(tmp_path)
    path.write_text("SELECT 1", encoding="utf8")
    (tmp_path / "0002_extra.sql").write_text("SELECT 2", encoding="utf8")
    with pytest.raises(migrator.MigrationError):
        migrator.discover(tmp_path)
