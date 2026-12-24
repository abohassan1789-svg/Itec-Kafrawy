"""اختبارات نظام الأمان والصلاحيات (المرحلة 1)."""

from __future__ import annotations

import psycopg
import pytest

from app.database import migrator
from app.repositories.security_repository import SecurityRepository
from app.security.password_hasher import PasswordHasher
from app.security.session import SESSION
from app.services import permission_registry as reg
from app.services.audit_service import AuditService, snapshot
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError, PermissionDenied
from app.services.permission_service import ALLOW, DENY, INHERIT, PermissionService, resolve_effective
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.user_service import UserService

FAST = PasswordHasher(iterations=1_000)   # أسرع في الاختبارات


@pytest.fixture(autouse=True)
def _clear_session():
    SESSION.clear()
    yield
    SESSION.clear()


@pytest.fixture()
def sec_db(temp_db):
    migrator.migrate(temp_db)
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    return temp_db


def login_admin(db):
    result = AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    assert result.ok, result.message
    return result.user


def perm_ids(db, *codes):
    rows = {p["permission_code"]: int(p["id"]) for p in SecurityRepository(db).list_permissions()}
    return [rows[c] for c in codes]


def audit_rows(db, entity, entity_id):
    return AuditService(db).history(entity, entity_id)


# ---- بدون قاعدة ---------------------------------------------------------------

def test_password_hasher_roundtrip():
    stored = FAST.hash("سر123")
    assert stored.startswith("pbkdf2_sha256$1000$")
    assert FAST.verify("سر123", stored)
    assert not FAST.verify("غلط", stored)
    assert not FAST.verify("x", None)
    assert not FAST.verify("x", "garbage")
    assert FAST.hash("a") != FAST.hash("a")          # salt مختلف كل مرة


def test_resolve_effective_most_specific_wins():
    perms = [{"id": 1}, {"id": 2}, {"id": 3}]
    role = {1: True, 2: True}
    user = {2: False, 3: True}
    result = resolve_effective(perms, role, user, is_full_access=False)
    assert result[1] == {"allowed": True, "source": "role"}
    assert result[2] == {"allowed": False, "source": "override"}   # المنع يغلب المجموعة
    assert result[3] == {"allowed": True, "source": "override"}    # السماح من غير المجموعة
    full = resolve_effective(perms, {}, {1: False}, is_full_access=True)
    assert all(v["allowed"] for v in full.values())


def test_registry_rows_are_unique_and_well_formed():
    rows = reg.build_permission_rows()
    codes = [r["permission_code"] for r in rows]
    assert len(codes) == len(set(codes))
    for r in rows:
        assert r["permission_code"] == f"{r['module_code']}.{r['target_code']}.{r['action_code']}"
    assert "sys.users.view" in codes and "sys.login_logs.export" in codes
    assert "sys.login_logs.create" not in codes        # سجل الدخول: عرض/تصدير بس
    assert [r["sort_order"] for r in rows] == sorted(r["sort_order"] for r in rows)


def test_session_denies_everything_without_login():
    assert not SESSION.can("sys.users.view")
    SESSION.start({"id": 5, "username": "x", "is_admin": False, "full_access": False,
                   "password_hash": "secret"}, {"sys.users.view"})
    assert SESSION.can("sys.users.view") and not SESSION.can("sys.users.edit")
    assert "password_hash" not in SESSION.user
    SESSION.start({"id": 1, "username": "a", "is_admin": True}, set())
    assert SESSION.can("anything.at.all")


def test_audit_snapshot_hides_secrets():
    snap = snapshot({"id": 1, "username": "u", "password_hash": "h", "photo": b"x", "notes": "n"})
    assert snap == {"id": 1, "username": "u", "notes": "n"}


# ---- القاعدة ------------------------------------------------------------------

def test_migration_creates_security_tables(sec_db):
    tables = {r["tablename"] for r in sec_db.fetch_all("SELECT tablename FROM pg_tables WHERE schemaname='sec'")}
    assert {"roles", "app_users", "permissions", "role_permissions", "user_permissions",
            "user_login_logs", "audit_log"} <= tables


def test_seed_admin_once(sec_db):
    assert AuthService(sec_db).seed_admin() is False
    users = SecurityRepository(sec_db).list_users()
    assert [u["username"] for u in users] == [DEFAULT_ADMIN_USERNAME]
    assert users[0]["is_admin"] and users[0]["full_access"]
    assert users[0]["password_hash"] != DEFAULT_ADMIN_PASSWORD


@pytest.mark.empty_db
def test_sync_adds_deactivates_and_keeps_grants(sec_db, monkeypatch):
    repo = SecurityRepository(sec_db)
    total = len(reg.build_permission_rows())
    assert len(repo.list_permissions()) == total
    again = PermissionsSyncService(sec_db).sync()
    assert again["added"] == 0 and again["deactivated"] == 0

    role_id = repo.create_role({"role_code": "R1", "role_name_ar": "مجموعة"})
    (pid,) = perm_ids(sec_db, "sys.users.view")
    repo.save_role_permissions(role_id, {pid: True})

    rows = [r for r in reg.build_permission_rows() if r["target_code"] != "users"]
    monkeypatch.setattr("app.services.permissions_sync_service.build_permission_rows", lambda: rows)
    from tests.catalog_support import pin_test_release
    from app.services import permissions_sync_service as sync
    user_id = repo.get_user_by_username(DEFAULT_ADMIN_USERNAME)["id"]
    repo.set_user_permission(user_id, pid, False)
    with pytest.raises(migrator.MigrationError):
        PermissionsSyncService(sec_db).sync()
    assert pid in {p["id"] for p in repo.list_permissions()}
    retired = frozenset(r["permission_code"] for r in reg.build_permission_rows() if r["target_code"] == "users")
    monkeypatch.setattr(sync, "RETIRED_CODES", retired)
    pin_test_release(sec_db, rows)
    summary = PermissionsSyncService(sec_db).sync()
    assert summary["deactivated"] == len(retired)
    assert repo.get_user_permission_map(user_id) == {pid: False}
    assert pid not in {p["id"] for p in repo.list_permissions()}
    assert summary["deactivated"] > 0
    assert len(repo.list_permissions(active_only=False)) == total            # مااتمسحش حاجة
    assert repo.get_role_permission_map(role_id) == {pid: True}              # المنح زي ما هو


def test_login_success_failure_and_logs(sec_db):
    auth = AuthService(sec_db, hasher=FAST)
    bad = auth.login(DEFAULT_ADMIN_USERNAME, "wrong")
    assert not bad.ok and bad.message == "كلمة المرور غير صحيحة"
    assert not auth.login("nobody", "x").ok
    assert not SESSION.is_authenticated

    ok = auth.login(DEFAULT_ADMIN_USERNAME.upper(), DEFAULT_ADMIN_PASSWORD)   # من غير حساسية حروف
    assert ok.ok and SESSION.is_admin and SESSION.username == DEFAULT_ADMIN_USERNAME
    logs = SecurityRepository(sec_db).list_login_logs()
    assert [l["status"] for l in logs] == ["success", "failed", "failed"]
    assert logs[1]["notes"] == "اسم المستخدم غير موجود"

    log_id = SESSION.login_log_id
    auth.logout()
    assert not SESSION.is_authenticated
    row = sec_db.fetch_one("SELECT logout_time FROM sec.user_login_logs WHERE id=%s", [log_id])
    assert row["logout_time"] is not None


def test_inactive_user_cannot_login(sec_db):
    login_admin(sec_db)
    users = UserService(sec_db, hasher=FAST)
    uid = users.create_user({"username": "ali"}, "pw")
    users.set_user_active(uid, False)
    SESSION.clear()
    result = AuthService(sec_db, hasher=FAST).login("ali", "pw")
    assert not result.ok and "موقوف" in result.message


def test_user_admin_rules_and_audit(sec_db):
    users = UserService(sec_db, hasher=FAST)
    with pytest.raises(PermissionDenied):                  # من غير دخول: ممنوع
        users.create_user({"username": "x"}, "pw")
    login_admin(sec_db)

    uid = users.create_user({"username": "Mona", "full_name": "منى"}, "pw1")
    with pytest.raises(BusinessError, match="مستخدم بالفعل"):
        users.create_user({"username": "mona"}, "pw2")
    with pytest.raises(BusinessError):
        users.create_user({"username": "  "}, "pw")

    users.update_user(uid, {"full_name": "منى علي", "job_title": "محاسبة"}, password="newpw")
    history = audit_rows(sec_db, "sec.app_users", uid)
    assert [h["action"] for h in history] == ["update", "create"]
    upd = history[0]
    assert upd["username"] == DEFAULT_ADMIN_USERNAME
    assert upd["details"]["before"]["full_name"] == "منى"
    assert upd["details"]["after"]["full_name"] == "منى علي"
    assert {"full_name", "job_title"} <= set(upd["details"]["changed"])
    assert upd["details"]["extra"] == {"password_changed": True}
    assert "password_hash" not in str(upd["details"])
    assert AuthService(sec_db, hasher=FAST).authenticate("mona", "newpw")[0] is not None


def test_last_admin_is_protected(sec_db):
    admin = login_admin(sec_db)
    users = UserService(sec_db, hasher=FAST)
    with pytest.raises(BusinessError, match="آخر مستخدم مدير"):
        users.update_user(admin["id"], {"is_admin": False, "full_access": False, "is_active": True})
    with pytest.raises(BusinessError):
        users.set_user_active(admin["id"], False)
    # والقاعدة نفسها بتمنع لو حد عدّل من برّه البرنامج:
    with pytest.raises(psycopg.errors.RaiseException):
        sec_db.execute("UPDATE sec.app_users SET is_active=false")
    assert audit_rows(sec_db, "sec.app_users", admin["id"]) == []      # مفيش سجل لعملية فشلت


def test_non_admin_cannot_escalate(sec_db):
    login_admin(sec_db)
    users = UserService(sec_db, hasher=FAST)
    perms = PermissionService(sec_db)
    role_id = perms.create_role({"role_code": "HR", "role_name_ar": "شؤون"})
    perms.save_role_permissions(role_id, dict.fromkeys(
        perm_ids(sec_db, "sys.users.view", "sys.users.create", "sys.users.edit", "sys.users.save"), True))
    uid = users.create_user({"username": "clerk", "role_id": role_id}, "pw")
    SESSION.clear()
    assert AuthService(sec_db, hasher=FAST).login("clerk", "pw").ok
    assert SESSION.can("sys.users.create") and not SESSION.can("sys.roles.view")
    with pytest.raises(PermissionDenied):
        users.create_user({"username": "boss", "is_admin": True}, "pw")
    with pytest.raises(PermissionDenied):
        users.update_user(uid, {"role_id": role_id, "full_access": True})
    users.create_user({"username": "helper", "role_id": role_id}, "pw")      # عادي مسموح


def test_roles_permissions_and_overrides(sec_db):
    login_admin(sec_db)
    perms = PermissionService(sec_db)
    users = UserService(sec_db, hasher=FAST)
    view, edit, logs = perm_ids(sec_db, "sys.users.view", "sys.users.edit", "sys.login_logs.view")

    role_id = perms.create_role({"role_code": "acc", "role_name_ar": "المحاسبين"})
    with pytest.raises(BusinessError, match="مستخدم قبل"):
        perms.create_role({"role_code": "ACC", "role_name_ar": "تاني"})
    perms.save_role_permissions(role_id, {view: True, edit: True, logs: False})
    uid = users.create_user({"username": "ahmed", "role_id": role_id}, "pw")
    user = SecurityRepository(sec_db).get_user(uid)
    assert perms.effective_codes(user) == {"sys.users.view", "sys.users.edit"}

    perms.set_user_overrides(uid, {edit: DENY, logs: ALLOW})
    assert perms.effective_codes(user) == {"sys.users.view", "sys.login_logs.view"}
    matrix = perms.user_matrix(uid)
    assert matrix[edit] == {"role": True, "override": DENY, "effective": False,
                            "source": "override", "has_password": False, "role_has_password": False}
    perms.set_user_overrides(uid, {edit: INHERIT})
    assert "sys.users.edit" in perms.effective_codes(user)
    perms.reset_user_overrides(uid)
    assert perms.effective_codes(user) == {"sys.users.view", "sys.users.edit"}

    perms.update_role(role_id, {"role_code": "acc", "role_name_ar": "المحاسبين", "is_active": False})
    assert perms.effective_codes(user) == set()                       # مجموعة موقوفة = ولا حاجة

    actions = [h["action"] for h in audit_rows(sec_db, "sec.roles", role_id)]
    assert actions == ["update", "permissions", "create"]
    granted = audit_rows(sec_db, "sec.roles", role_id)[1]["details"]["extra"]
    assert granted == {"added": ["sys.users.edit", "sys.users.view"], "removed": []}

    with pytest.raises(BusinessError, match="فيها مستخدمين"):
        perms.delete_role(role_id)


def test_grouped_matrix_follows_sidebar(sec_db):
    entries = PermissionService(sec_db).grouped_matrix()
    assert entries[0] == {"kind": "header", "gid": "acc", "level": 0, "title": "📒  الحسابات", "count": 16}
    sys_header = next(e for e in entries if e["kind"] == "header" and e["gid"] == "sys")
    assert sys_header == {"kind": "header", "gid": "sys", "level": 0, "title": "🔐  النظام والصلاحيات", "count": 9}
    targets = [e["row"]["target_code"] for e in entries if e["kind"] == "target"]
    sales_header = next(e for e in entries if e["kind"] == "header" and e["gid"] == "sales")
    assert sales_header["count"] == 9
    purch_header = next(e for e in entries if e["kind"] == "header" and e["gid"] == "purch")
    assert purch_header["count"] == 4
    assert targets == ["chart_of_accounts", "default_accounts", "cost_centers", "journal_entries", "opening_balances", "account_statement", "trial_balance", "partners", "partner_transactions", "expenses", "expense_types", "fixed_assets", "depreciation", "asset_disposals", "fx_revaluation", "year_closing", "customer_groups", "customers", "sales_invoices", "sales_returns", "fake_dispatches", "projects", "sales_engineers", "engineer_commissions", "engineer_payments", "supplier_groups", "suppliers", "purchase_invoices", "purchase_returns", "employees", "custody", "warehouses", "units_brands", "item_categories", "items", "opening_stock", "stock_transfers", "stock_counts", "cost_differences", "treasuries", "banks", "cash_transfers", "customer_receipts", "supplier_payments", "customer_cheques", "supplier_cheques", "treasury_statement", "bank_statement", "customer_statement", "customer_statement_detail", "supplier_statement", "supplier_statement_detail", "engineer_statement", "debt_aging", "control_reconciliation", "general_ledger", "purchases_report", "sales_report", "vat_return", "project_profitability", "engineer_commissions_report", "payment_vouchers_report", "receipt_vouchers_report", "expenses_report", "income_statement", "balance_sheet", "cash_flow", "equity_statement", "trial_balance_report", "warehouse_report", "item_movement", "item_warehouse_balances", "warehouse_balances", "stock_transfer_report", "stock_valuation", "top_issued_items", "stagnant_items", "depreciation_report", "fx_revaluation_report", "daily_summary", "kpi_dashboard", "kpi_map", "kpi_orders", "backup", "company", "fiscal_years", "currencies", "tax_codes", "users", "roles", "user_permissions", "login_logs"]


def test_action_password(sec_db, monkeypatch):
    # نضيف شاشة وهمية فيها «حذف الكل» عشان نجرب كلمة سر الإجراء.
    demo = reg.Section("acc", "الحسابات", "Accounts", "📒", groups=(
        reg.Group(None, (reg.Target("journal", "القيود", "Journal"),)),))
    monkeypatch.setattr(reg, "SECTIONS", (demo, *[s for s in reg.SECTIONS if s.id != "acc"]))
    from tests.catalog_support import add_fixture_permission
    for row in reg.build_permission_rows():
        if row["target_code"] == "journal":
            add_fixture_permission(sec_db, row)
    admin = login_admin(sec_db)
    perms = PermissionService(sec_db)
    (delete_all, view) = perm_ids(sec_db, "acc.journal.delete_all", "acc.journal.view")

    role_id = perms.create_role({"role_code": "J", "role_name_ar": "قيود"})
    uid = UserService(sec_db, hasher=FAST).create_user({"username": "j", "role_id": role_id}, "pw")
    user = SecurityRepository(sec_db).get_user(uid)

    with pytest.raises(BusinessError, match="مالهاش كلمة سر"):
        perms.set_role_action_password(role_id, view, "x")
    assert perms.verify_action_password(user, "acc.journal.delete_all", "x") is None
    perms.set_role_action_password(role_id, delete_all, "9999")
    assert perms.get_role_password_ids(role_id) == {delete_all}
    assert perms.verify_action_password(user, "acc.journal.delete_all", "9999") is True
    assert perms.verify_action_password(user, "acc.journal.delete_all", "1") is False

    perms.set_user_overrides(uid, {delete_all: DENY})                  # المنع يلغي كلمة سر المجموعة
    assert perms.verify_action_password(user, "acc.journal.delete_all", "9999") is None
    assert perms.set_user_delete_all_password(uid, "7777") == 1        # كلمة سر المستخدم نفسه
    assert perms.verify_action_password(user, "acc.journal.delete_all", "7777") is True

    perms.save_role_permissions(role_id, {delete_all: False})          # سحب الصلاحية يمسح كلمة سرها
    assert perms.get_role_password_ids(role_id) == set()
    assert admin["is_admin"]


def test_audit_is_in_same_transaction_and_append_only(sec_db):
    login_admin(sec_db)
    audit = AuditService(sec_db)
    with pytest.raises(RuntimeError):
        with sec_db.atomic() as tx:
            audit.record(tx, action="create", entity="demo", entity_id=1, after={"a": 1})
            raise RuntimeError("الحفظ فشل")
    assert audit.history("demo", 1) == []                              # رجع مع الحفظ

    with sec_db.atomic() as tx:
        audit.record(tx, action="update", entity="demo", entity_id=2, before={"a": 1}, after={"a": 2},
                     lines={"demo_lines": {"before": [{"n": 1}], "after": [{"n": 1}, {"n": 2}]}})
    (row,) = audit.history("demo", 2)
    assert row["details"]["lines"]["demo_lines"]["after"] == [{"n": 1}, {"n": 2}]
    assert row["details"]["changed"] == ["a"]
    with pytest.raises(psycopg.errors.RaiseException, match="للقراءة بس"):
        sec_db.execute("UPDATE sec.audit_log SET action='delete'")
    with pytest.raises(psycopg.errors.RaiseException):
        sec_db.execute("DELETE FROM sec.audit_log")


def test_require_without_login():
    with pytest.raises(PermissionDenied):
        PermissionService.require("sys.users.create")


@pytest.mark.parametrize("change", ["role", "override", "remove_allow", "inactive_role", "inactive_admin"])
def test_other_workstation_revokes_next_write(sec_db, monkeypatch, change):
    from app.database.db import Database
    from app.security.session import SessionContext
    from app.services import auth_service, permission_service, user_service, audit_service

    login_admin(sec_db)
    permissions = PermissionService(sec_db)
    users = UserService(sec_db, hasher=FAST)
    code = "sys.users.create"
    pid, save = perm_ids(sec_db, code, "sys.users.save")
    role = {"role_code": "office", "role_name_ar": "المكتب"}
    rid = permissions.create_role(role)
    permissions.save_role_permissions(rid, {pid: True, save: True})
    uid = users.create_user({"username": "operator", "role_id": rid,
                             "is_admin": change == "inactive_admin"}, "pw")
    if change == "remove_allow":
        permissions.save_role_permissions(rid, {pid: False})
        permissions.set_user_overrides(uid, {pid: ALLOW})
    # جهاز تاني بنفس قاعدة الاختبار، باتصال وجلسة دخول مستقلين.
    remote = Database(sec_db.settings)
    session = SessionContext()
    try:
        with monkeypatch.context() as patch:
            for module in (auth_service, permission_service, user_service, audit_service):
                patch.setattr(module, "SESSION", session)
            assert AuthService(remote, hasher=FAST).login("operator", "pw").ok
            other = UserService(remote, hasher=FAST)
            assert other.create_user({"username": "before"}, "pw")

        assert SESSION.user_id != session.user_id
        if change == "role":
            permissions.save_role_permissions(rid, {pid: False})
        elif change == "override":
            permissions.set_user_overrides(uid, {pid: DENY})
        elif change == "remove_allow":
            permissions.set_user_overrides(uid, {pid: INHERIT})
        elif change == "inactive_role":
            permissions.update_role(rid, {**role, "is_active": False})
        else:
            users.set_user_active(uid, False)

        for module in (auth_service, permission_service, user_service, audit_service):
            monkeypatch.setattr(module, "SESSION", session)
        with pytest.raises(PermissionDenied):
            other.create_user({"username": "after"}, "pw")
        assert SecurityRepository(sec_db).get_user_by_username("after") is None
        assert not session.can(code)
        assert not session.is_admin
    finally:
        session.clear()
        remote.close()


def test_live_check_refreshes_all_codes_once_and_fails_closed(sec_db, monkeypatch):
    from unittest.mock import Mock

    admin = login_admin(sec_db)
    repo = SecurityRepository(sec_db)
    uid = admin["id"]
    UserService(sec_db, hasher=FAST).create_user({"username": "backup_admin", "is_admin": True}, "pw")
    view, = perm_ids(sec_db, "sys.users.view")
    repo.set_user_permission(uid, view, True)
    sec_db.execute("UPDATE sec.app_users SET is_admin=false, full_access=false WHERE id=%s", [uid])
    from app.database.db import Database

    read = Mock(wraps=Database.fetch_one)
    monkeypatch.setattr(Database, "fetch_one", lambda db, *a, **kw: read(db, *a, **kw))
    PermissionService.require("sys.users.view")
    assert not SESSION.is_admin and SESSION.allowed_codes == {"sys.users.view"}
    assert not SESSION.can("sys.users.edit")
    assert read.call_count == 1 and read.call_args.args[0] is not sec_db
    read.side_effect = psycopg.OperationalError()
    assert not PermissionService.can_current("sys.users.view")
    with pytest.raises(psycopg.OperationalError):
        PermissionService.require("sys.users.view")


def test_sec01_login_race(sec_db, monkeypatch):
    from app.database.db import Database

    login_admin(sec_db)
    uid = UserService(sec_db, hasher=FAST).create_user({"username": "race"}, "pw")
    SESSION.clear()
    auth = AuthService(sec_db, hasher=FAST)
    original = auth.authenticate

    def deactivate(*args):
        result = original(*args)
        other = Database(sec_db.settings)
        try:
            other.execute("UPDATE sec.app_users SET is_active=false WHERE id=%s", [uid])
        finally:
            other.close()
        return result

    monkeypatch.setattr(auth, "authenticate", deactivate)
    assert not auth.login("race", "pw").ok and not SESSION.is_authenticated
    assert [r["status"] for r in auth.repository.list_login_logs(keyword="race")] == ["failed"]
    assert auth.repository.get_user(uid)["last_login_at"] is None


def test_sec01_pdf_worker_cannot_inherit_business_snapshot(sec_db):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    from app.database.db import Database
    from app.printing.statement_job import StatementRequest

    login_admin(sec_db)
    uid = UserService(sec_db, hasher=FAST).create_user({"username": "reader"}, "pw")
    repo = SecurityRepository(sec_db)
    view, export = perm_ids(sec_db, "sys.login_logs.view", "sys.login_logs.export")
    for pid in (view, export):
        repo.set_user_permission(uid, pid, True)
    assert AuthService(sec_db).login("reader", "pw").ok
    request = StatementRequest(sec_db.settings, SimpleNamespace(PERM="sys.login_logs"), {}, (), bytes, {})
    other = Database(sec_db.settings)
    try:
        with sec_db.atomic() as tx, ThreadPoolExecutor(1) as pool:
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            sql = "SELECT allowed FROM sec.user_permissions WHERE user_id=%s AND permission_id=%s"
            assert tx.fetch_value(sql, [uid, export])
            pool.submit(request.authorize).result(timeout=5)
            SecurityRepository(other).set_user_permission(uid, export, False)
            assert tx.fetch_value(sql, [uid, export])
            with pytest.raises(PermissionDenied):
                pool.submit(request.authorize).result(timeout=5)
    finally:
        other.close()


def test_sec01_isolated_connections_and_cleanup(sec_db, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    from types import SimpleNamespace
    from app.printing.statement_job import StatementRequest

    login_admin(sec_db)
    original = SecurityRepository.session_authorization
    reads = []

    def capture(repo, *args, **kw):
        conn = repo.db.connection()
        assert conn.autocommit
        reads.append((conn, conn.info.backend_pid))
        return original(repo, *args, **kw)

    monkeypatch.setattr(SecurityRepository, "session_authorization", capture)
    req = StatementRequest(sec_db.settings, SimpleNamespace(PERM="sys.login_logs"), {}, (), bytes, {})
    req.authorize()
    assert len(reads) == 1
    with ThreadPoolExecutor(1) as pool:
        with sec_db.atomic() as tx:
            pool.submit(req.authorize).result(timeout=5)
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            assert len(reads) == 2
            assert len({reads[0][1], reads[1][1], sec_db.connection().info.backend_pid}) == 3
            assert reads[1][0].closed and not reads[0][0].closed
    wrong = replace(req, settings=replace(sec_db.settings, db_name="itec_test_wrong"))
    with pytest.raises(PermissionDenied):
        wrong.authorize()
    AuthService(sec_db).logout()
    assert all(c.closed for c, _ in reads)
    login_admin(sec_db)
    with pytest.raises(PermissionDenied):
        req.authorize()


def test_sec01_qt_workers_release_connections(sec_db):
    from threading import Barrier
    from PySide6.QtCore import QThreadPool

    login_admin(sec_db)
    PermissionService.require("sys.login_logs.view")
    query = "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()"
    before = sec_db.fetch_value(query)
    pool = QThreadPool()
    pool.setMaxThreadCount(5)
    ready = Barrier(5, timeout=10)
    done = []

    def check():
        ready.wait()
        PermissionService.require("sys.login_logs.view")
        done.append(True)

    for _ in range(5):
        pool.start(check)
    assert pool.waitForDone(15000) and len(done) == 5
    from time import sleep
    for _ in range(50):
        if sec_db.fetch_value(query) == before:
            break
        sleep(.01)
    assert sec_db.fetch_value(query) == before


def test_sec01_read_permissions_by_screen(sec_db):
    from app.database.db import Database
    from app.services.customer_service import CustomerService
    from app.services.expense_service import ExpenseService
    from app.services.purchase_invoice_service import PurchaseInvoiceService
    from app.services.stock_count_service import StockCountService

    login_admin(sec_db)
    uid = UserService(sec_db, hasher=FAST).create_user({"username": "reader"}, "pw")
    repo = SecurityRepository(sec_db)
    ids = {p["permission_code"]: p["id"] for p in repo.list_permissions()}
    pid = ids["purch.purchase_invoices.view"]
    repo.set_user_permission(uid, pid, True)
    assert AuthService(sec_db).login("reader", "pw").ok
    purchase = PurchaseInvoiceService(sec_db)
    assert purchase.list_invoices(None, None) == []
    assert purchase.choices()
    for read in (CustomerService(sec_db).lookup_customers, ExpenseService(sec_db).choices,
                 StockCountService(sec_db).choices):
        with pytest.raises(PermissionDenied):
            read()
    other = Database(sec_db.settings)
    try:
        SecurityRepository(other).set_user_permission(uid, pid, False)
        with pytest.raises(PermissionDenied):
            purchase.count_invoices(None, None)
        assert SESSION.is_authenticated
    finally:
        other.close()


def test_stage2_optional_warning_and_rotation(sec_db):
    from types import SimpleNamespace
    from app.main import _admin_notices
    from app.services.user_service import UserService

    auth = AuthService(sec_db)
    initial = auth.login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    startup = SimpleNamespace(superuser=True)
    assert initial.ok and initial.default_admin_password
    assert len(_admin_notices(initial, startup, sec_db.settings)) == 2
    users = UserService(sec_db)
    uid = initial.user["id"]
    users.update_user(uid, users.get_user(uid), "test-only-rotation")
    users.create_user({"username": "normal-stage2"}, DEFAULT_ADMIN_PASSWORD)
    auth.logout()
    assert not auth.login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    changed = auth.login(DEFAULT_ADMIN_USERNAME, "test-only-rotation")
    assert changed.ok and not changed.default_admin_password
    assert not _admin_notices(changed, SimpleNamespace(superuser=False), sec_db.settings)
    auth.logout()
    normal = auth.login("normal-stage2", DEFAULT_ADMIN_PASSWORD)
    assert normal.ok and not normal.default_admin_password
    assert not _admin_notices(normal, startup, sec_db.settings)
    auth.logout()


def test_stage2_full_access_admin_notices(sec_db):
    from types import SimpleNamespace
    from app.main import _admin_notices
    from app.services.user_service import UserService

    auth = AuthService(sec_db)
    login = auth.login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    assert login.ok
    users = UserService(sec_db)
    uid = login.user["id"]
    users.update_user(uid, {**users.get_user(uid), "is_admin": False, "full_access": True})
    users.create_user({"username": "ordinary-stage2"}, DEFAULT_ADMIN_PASSWORD)
    auth.logout()
    admin = auth.login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD)
    assert admin.ok and SESSION.is_admin and not admin.user["is_admin"] and admin.user["full_access"]
    startup = SimpleNamespace(superuser=True)
    settings = SimpleNamespace(password_issue="legacy")
    notices = _admin_notices(admin, startup, settings)
    assert len(notices) == 3 and admin.default_admin_password
    auth.logout()
    ordinary = auth.login("ordinary-stage2", DEFAULT_ADMIN_PASSWORD)
    assert ordinary.ok and not SESSION.is_admin and not ordinary.default_admin_password
    assert not _admin_notices(ordinary, startup, settings)
    auth.logout()
