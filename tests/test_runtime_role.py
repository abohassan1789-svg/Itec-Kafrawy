"""Opt in only on a disposable, socket-only test cluster with local peer/trust for test roles."""
from dataclasses import replace
import os
from pathlib import Path
import subprocess
import uuid

import psycopg
from psycopg import sql
import pytest

from app.database.db import Database
from app.security.session import SESSION
from app.services.auth_service import AuthService, DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD
from app.services.startup_service import prepare_database
from app.services.purchase_invoice_service import PurchaseInvoiceService
from app.services.sales_invoice_service import SalesInvoiceService
from tests.test_sales_invoices import env, qapp, buy, data, line  # noqa: F401


@pytest.fixture
def restricted(env):
    owner = env["db"]
    s = owner.settings
    if not os.getenv("ITEC_TEST_RUNTIME_SOCKET"):
        pytest.skip("requires a disposable Unix-socket-only cluster")
    assert s.db_host.startswith("/") and s.db_host == os.environ["ITEC_TEST_RUNTIME_SOCKET"]
    assert s.db_name.startswith("itec_test_") and owner.fetch_value("SELECT current_database()") == s.db_name
    assert owner.fetch_value("SHOW listen_addresses") == ""
    assert prepare_database(owner).ok
    name = "itec_test_role_Station_" + uuid.uuid4().hex
    ident = sql.Identifier(name)
    script = Path(__file__).resolve().parents[1] / "deploy" / "runtime_role.sql"
    subprocess.run(["psql", "-X", "-w", "-h", s.db_host, "-p", str(s.db_port), "-U", s.db_user,
                    "-d", s.db_name, "-v", "runtime_role=" + name, "-f", str(script)], check=True)
    db = Database(replace(s, db_user=name, db_password="", runtime_only=True))
    try:
        assert not owner.fetch_value("SELECT rolcanlogin FROM pg_roles WHERE rolname=%s", [name])
        owner.execute(sql.SQL("ALTER ROLE {} LOGIN").format(ident))
        assert db.fetch_value("SELECT current_user") == name
        yield db, owner, ident
    finally:
        SESSION.clear()
        db.close()
        owner.execute(sql.SQL("DROP OWNED BY {}").format(ident))
        owner.execute(sql.SQL("DROP ROLE {}").format(ident))


def test_runtime_trade_and_guards(env, restricted, monkeypatch):
    db, owner, ident = restricted
    monkeypatch.setattr("app.database.migrator.migrate", lambda *a, **kw: pytest.fail("DDL"))
    result = prepare_database(db)
    assert result.ok and not result.admin_created and not result.applied_now, result.message
    auth = AuthService(db)
    assert auth.login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    from app.services.company_service import CompanyService
    company = CompanyService(db)
    company.save_company({"name_ar": "شركة اختبار"})
    assert company.get_company()["name_ar"] == "شركة اختبار"
    buy(dict(env, purchase=PurchaseInvoiceService(db)))
    svc = SalesInvoiceService(db)
    iid = svc.save_draft(None, data(env, [line(env)]))
    draft = svc.get_invoice(iid)
    assert draft["status"] == "draft" and draft["invoice_no"] is None
    svc.post(iid, expected_version=draft["row_version"])
    assert svc.get_invoice(iid)["status"] == "posted"
    auth.logout()
    for command in ("CREATE TABLE core.forbidden (id int)", "DELETE FROM core.schema_migrations WHERE false",
                    "UPDATE sec.permissions SET is_active=false WHERE false", "DELETE FROM sec.audit_log WHERE false"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute(command)


def test_runtime_refuses_privilege_or_schema_drift(restricted):
    db, owner, ident = restricted
    assert prepare_database(db).ok
    from app.services.connection_service import test_connection
    assert test_connection(db.settings.profile()).ok
    assert not test_connection(replace(owner.settings.profile(), runtime_only=True)).ok
    owner.execute(sql.SQL("REVOKE INSERT ON sales.sales_invoices FROM {}").format(ident))
    assert not test_connection(db.settings.profile()).ok
    owner.execute(sql.SQL("GRANT INSERT ON sales.sales_invoices TO {}").format(ident))
    owner.execute(sql.SQL("GRANT UPDATE ON sec.user_login_logs TO {}").format(ident))
    assert not prepare_database(db).ok
    owner.execute(sql.SQL("REVOKE UPDATE ON sec.user_login_logs FROM {}").format(ident))
    owner.execute(sql.SQL("GRANT UPDATE (logout_time) ON sec.user_login_logs TO {}").format(ident))
    assert prepare_database(db).ok
    owner.execute(sql.SQL("GRANT CREATE ON SCHEMA core TO {}").format(ident))
    assert not prepare_database(db).ok
    owner.execute(sql.SQL("REVOKE CREATE ON SCHEMA core FROM {}").format(ident))
    owner.execute("UPDATE core.schema_migrations SET checksum=repeat('0',64) WHERE version=1")
    assert not prepare_database(db).ok
    assert owner.fetch_value("SELECT checksum FROM core.schema_migrations WHERE version=1") == "0"*64


def test_runtime_backup(restricted, tmp_path):
    from app.services.backup_service import dump

    db, owner, ident = restricted
    # pytest also stores seed snapshots in a schema that is absent from installations.
    if owner.fetch_value("SELECT to_regnamespace('zz_test_seed') IS NOT NULL"):
        owner.execute(sql.SQL("GRANT USAGE ON SCHEMA zz_test_seed TO {}").format(ident))
        owner.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA zz_test_seed TO {}").format(ident))
    assert not db.fetch_value("SELECT has_sequence_privilege('acc.accounts_id_seq','UPDATE')")
    path = tmp_path / "station.sql"
    dump(db.settings, path)
    assert b"PostgreSQL database dump complete" in path.read_bytes()


def test_stage2_rejects_delegation_and_accepts_ordinary_rights(restricted):
    from app.services.connection_service import test_connection

    db, owner, ident = restricted
    profile = db.settings.profile()
    assert prepare_database(db).ok and test_connection(profile).ok
    accepted = []
    for privilege in (
        "SELECT ON sec.app_users",
        "SELECT (username) ON sec.app_users",
        "USAGE ON SCHEMA sec",
        "USAGE ON SEQUENCE acc.accounts_id_seq",
        "EXECUTE ON FUNCTION inv.items_guard()",
        "CONNECT ON DATABASE " + sql.Identifier(owner.settings.db_name).as_string(),
    ):
        grant = sql.SQL(privilege)  # fixed test cases and quoted disposable database
        owner.execute(sql.SQL("GRANT {} TO {} WITH GRANT OPTION").format(grant, ident))
        try:
            if prepare_database(db).ok:
                accepted.append(("startup", privilege))
            if test_connection(profile).ok:
                accepted.append(("test", privilege))
        finally:
            owner.execute(sql.SQL("REVOKE GRANT OPTION FOR {} FROM {}").format(grant, ident))
        assert prepare_database(db).ok and test_connection(profile).ok, privilege
    assert not accepted, accepted


def test_stage2_default_grant_option(restricted):
    db, owner, ident = restricted
    defaults = "ALTER DEFAULT PRIVILEGES IN SCHEMA sec "
    owner.execute(sql.SQL(defaults + "GRANT SELECT ON TABLES TO {} WITH GRANT OPTION").format(ident))
    try:
        assert not prepare_database(db).ok
        owner.execute(sql.SQL(defaults + "REVOKE GRANT OPTION FOR SELECT ON TABLES FROM {}").format(ident))
        assert prepare_database(db).ok
    finally:
        owner.execute(sql.SQL(defaults + "REVOKE SELECT ON TABLES FROM {}").format(ident))


def test_runtime_catalog_is_read_only_and_exact(restricted, monkeypatch):
    from app.database import migrator
    from app.services import permissions_sync_service as catalog
    from app.services.connection_service import test_connection

    db, owner, _ = restricted
    profile = db.settings.profile()
    before = owner.fetch_all("SELECT * FROM sec.permissions ORDER BY id")
    assert prepare_database(db).ok and test_connection(profile).ok
    with pytest.raises(migrator.MigrationError, match="الصيانة"):
        catalog.PermissionsSyncService(db).sync()
    rows = catalog.build_permission_rows()
    rows[-1]["sort_order"] += 1
    with monkeypatch.context() as m:
        m.setattr(catalog, "build_permission_rows", lambda: rows)
        assert not prepare_database(db).ok and not test_connection(profile).ok
    assert prepare_database(db).ok
    assert before == owner.fetch_all("SELECT * FROM sec.permissions ORDER BY id")
