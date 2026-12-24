"""Real SQL drill only on the socket-only disposable cluster checked by restricted()."""
from dataclasses import replace
import json
import time
import uuid

import psycopg
from psycopg import sql
import pytest

from app.database.db import Database
from app.services import server_backup as vault
from app.services.errors import BusinessError
from app.services.startup_service import prepare_database
from tests.conftest import _drop
from tests.test_runtime_role import restricted, env, qapp, buy, line, data, SalesInvoiceService  # noqa: F401


@pytest.fixture
def store(restricted, tmp_path):
    db, owner, ident = restricted
    if owner.fetch_value("SELECT to_regnamespace('zz_test_seed') IS NOT NULL"):
        owner.execute(sql.SQL("GRANT USAGE ON SCHEMA zz_test_seed TO {}").format(ident))
        owner.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA zz_test_seed TO {}").format(ident))
    args = tmp_path / "vault", db.settings, db.settings.db_name
    vault.initialize(*args)
    return args


def test_snapshot_drill(store, restricted, env, monkeypatch):
    root, s, name = store
    _, owner, _ = restricted
    from tests.test_fixed_assets import _att_row, _insert, PDF
    asset = _insert(owner, purchase_date="2024-01-10", depreciation_start="2024-02-01")
    attachment = _att_row(owner, asset["id"], PDF)
    buy(env)
    svc = SalesInvoiceService(owner)
    iid = svc.save_draft(None, data(env, [line(env)]))
    svc.post(iid, expected_version=svc.get_invoice(iid)["row_version"])
    totals = "SELECT count(*) AS n,sum(debit) AS dr,sum(credit) AS cr FROM acc.journal_lines"
    before = owner.fetch_one(totals)
    assert before["dr"] == before["cr"] > 0
    dump = vault.pg.dump

    def concurrent(*args, **kw):
        buy(env)
        return dump(*args, **kw)

    monkeypatch.setattr(vault.pg, "dump", concurrent)
    start = time.monotonic()
    vault.run(*store)
    elapsed = time.monotonic() - start
    assert before != owner.fetch_one(totals)
    assert vault.health(root, name, max_hours=1)["schema"] == 79
    admin = replace(owner.settings, db_name="postgres")
    target = "itec_test_restore_" + uuid.uuid4().hex
    assert not owner.fetch_value("SELECT 1 FROM pg_database WHERE datname=%s", [target])
    other = Database(replace(s, db_name=target))
    try:
        start = time.monotonic()
        assert vault.drill(root, admin, name, target)["verified"]
        print(f"synthetic backup {elapsed:.3f}s drill {time.monotonic()-start:.3f}s")
        assert prepare_database(other).ok
        assert other.fetch_one(totals) == before
        assert other.fetch_value("SELECT file_data FROM acc.fixed_asset_attachments WHERE id=%s", [attachment]) == PDF
        assert other.fetch_one("SELECT * FROM sales.sales_invoices WHERE id=%s", [iid]) == owner.fetch_one(
            "SELECT * FROM sales.sales_invoices WHERE id=%s", [iid])
        with pytest.raises(psycopg.errors.DuplicateDatabase):
            vault.drill(root, admin, name, target)
        assert other.fetch_one(totals) == before
    finally:
        other.close()
        _drop(admin, target)


def test_retention_failure_and_integrity(store, monkeypatch):
    root, s, name = store
    foreign = root / ("itec-server-" + uuid.uuid4().hex + ".sql")
    foreign.write_bytes(b"not managed")
    first = vault.run(*store)
    second = vault.run(*store)
    with pytest.raises(BusinessError):
        vault.health(root, name, max_hours=0)
    with vault.exclusive(root), pytest.raises(OSError):
        vault.run(*store, keep=1)

    def fail(settings, path, **kwargs):
        path.write_bytes(b"partial")
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(vault.pg, "dump", fail)
        with pytest.raises(OSError):
            vault.run(*store, keep=1)
    with pytest.raises(BusinessError):
        vault.health(root, name, max_hours=1)
    assert first.exists() and second.exists() and not list(root.glob("*.partial"))
    third = vault.run(*store, keep=2)
    assert not first.exists() and second.exists() and third.exists() and foreign.read_bytes() == b"not managed"
    with third.open("r+b") as stream:
        stream.write(b"!")
    with pytest.raises(BusinessError):
        vault.health(root, name, max_hours=1)
    with pytest.raises(BusinessError):
        vault.run(*store, keep=1)
    assert second.exists() and third.exists() and foreign.exists()


def test_paths_identity_and_links(store, tmp_path, restricted, monkeypatch):
    root, s, name = store
    admin = replace(restricted[1].settings, db_name="postgres")
    with pytest.raises(FileExistsError):
        vault.initialize(*store)
    for invalid in (replace(s, db_host="example.invalid"), replace(s, db_name="postgres"),
                    replace(s, db_user="bad name"), replace(s, password_issue="legacy")):
        with pytest.raises(BusinessError):
            vault.run(root, invalid, name)
    with pytest.raises(BusinessError):
        vault.run(*store, keep=0)
    with pytest.raises(BusinessError):
        vault.drill(root, admin, name, name)
    with pytest.raises(BusinessError):
        vault.drill(root, admin, name, "itec_test_restore_x;")
    with monkeypatch.context() as patch:
        patch.setenv("PGHOSTADDR", "127.0.0.1")
        with pytest.raises(BusinessError):
            vault.run(*store)
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(OSError):
        vault.run(alias, s, name)
    with monkeypatch.context() as patch:
        patch.setattr(vault, "_identity", lambda _: -1)
        with pytest.raises(BusinessError):
            vault.run(*store)
    backup = vault.run(*store)
    other = tmp_path / "other"
    backup.rename(other)
    backup.symlink_to(other)
    with pytest.raises(OSError):
        vault.run(*store, keep=1)
    assert other.exists() and backup.is_symlink()
    index = root / vault.INDEX
    state = json.loads(index.read_bytes())
    state["copies"][0]["name"] = "../other"
    index.write_text(json.dumps(state))
    with pytest.raises(BusinessError):
        vault.run(*store, keep=1)
    assert other.exists()


def test_cli(store, tmp_path, capsys):
    from app.server_backup import main
    root, s, name = store
    config = tmp_path / "server.json"
    profile = s.profile().to_dict()
    config.write_text(json.dumps(profile))
    args = ["--directory", str(root), "--expect-db", name]
    assert main(["run", *args, "--config", str(config)]) == 0
    assert main(["health", *args, "--max-hours", "1"]) == 0
    assert '"schema": 79' in capsys.readouterr().out
    profile["database"]["password"] = "plain:c2VjcmV0"
    config.write_text(json.dumps(profile))
    assert main(["run", *args, "--config", str(config)]) != 0
    output = capsys.readouterr().out
    assert "c2VjcmV0" not in output and "secret" not in output
    with pytest.raises(SystemExit):
        main(["drill", *args, "--config", str(config), "--target", "itec_test_restore_missing"])


def test_locked_retention_and_corrupt_drill(store, restricted, monkeypatch):
    root, s, name = store
    original = vault.run(*store)
    real = type(original).unlink

    def locked(path, *args, **kw):
        if path == original:
            raise PermissionError
        return real(path, *args, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(type(original), "unlink", locked)
        with pytest.raises(PermissionError):
            vault.run(*store, keep=1)
    assert original.exists() and len(vault._read(root, name)["copies"]) == 2
    current = vault.run(*store, keep=1)
    assert not original.exists()
    with current.open("r+b") as stream:
        stream.write(b"!")
    admin = replace(restricted[1].settings, db_name="postgres")
    monkeypatch.setattr(vault.repo, "create_drill", lambda *_: pytest.fail("unverified SQL"))
    with pytest.raises(BusinessError):
        vault.drill(root, admin, name, "itec_test_restore_corrupt")


def test_sanitized_tool_invocation(tmp_path, monkeypatch):
    from app.config.settings import Settings
    from types import SimpleNamespace
    monkeypatch.setenv("DB_PASSWORD", "not-inherited")
    monkeypatch.setattr(vault.pg, "pg_tool", lambda: "/trusted/pg_dump")

    def inspect(argv, **kw):
        assert isinstance(argv, list) and "sentinel" not in str(argv) and not kw.get("shell")
        assert kw["env"]["PGPASSWORD"] == "sentinel" and "DB_PASSWORD" not in kw["env"]
        return SimpleNamespace(returncode=1, stderr=b"sentinel")

    monkeypatch.setattr(vault.pg.subprocess, "run", inspect)
    with pytest.raises(BusinessError) as exc:
        vault.pg.dump(Settings(db_password="sentinel"), tmp_path / "test.partial", snapshot="sample")
    assert "sentinel" not in str(exc.value)
