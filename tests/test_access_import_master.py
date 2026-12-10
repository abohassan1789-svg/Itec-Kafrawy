"""اختبار نقل البيانات الأساسية من الأكسس (المرحلة 11 — ``AccessImportService.import_master``) — **ببيانات وهمية**:
العملاء والموردين (الاسم المتكرر · الرقم الضريبي المتكرر · الإيميل الغلط · المورد المجمّد) · الموظفين بأدوارهم ·
الخزينة على 110101 · البنوك بحسابات في الدليل و«البنك الافتراضي» · أوامر التوريد (الرقم المتكرر والفاضي · العملة ·
شامل · بيان · مركز 23) · التشغيل مرتين · يا كله يا مفيش · وقاعدة شبه DBITEC بعد مسح الخزائن والبنوك."""

from __future__ import annotations

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_import_service import AccessImportService, tax_text
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService
from app.tools.import_access import start_admin_session


@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    yield temp_db
    SESSION.clear()


def wipe_cash(db) -> None:
    """زي DBITEC بعد مسح التجريبي (2026-12-10): مفيش خزائن ولا بنوك والحسابات فاضلة في الدليل."""
    with db.atomic() as tx:
        tx.execute("SET LOCAL session_replication_role = replica")
        tx.execute("DELETE FROM cash.bank_accounts")
        tx.execute("DELETE FROM cash.banks")
        tx.execute("DELETE FROM cash.treasuries")


def fake() -> dict:
    return {
        "customers": [
            {"id": 93, "name": " شركة  ألفا ", "mobile": "0100", "address": None, "vat": 200000001.0,
             "contact": "م. علي", "email": "a@alpha.com"},
            {"id": 94, "name": "شركة ألفا", "mobile": None, "address": "القاهرة", "vat": 200000001.0,
             "contact": None, "email": "مش إيميل"},
            {"id": 95, "name": "بيتا", "mobile": None, "address": None, "vat": 0.0, "contact": None, "email": None},
        ],
        "suppliers": [
            {"id": 88, "name": "مورد ألف", "mobile": None, "address": None, "vat": 7777.0, "contact": None,
             "email": None, "frozen": False},
            {"id": 89, "name": "مورد قديم", "mobile": None, "address": None, "vat": None, "contact": None,
             "email": None, "frozen": True},
        ],
        "employees": [{"id": 1, "name": "محمود", "phone": "0111", "address": None},
                      {"id": 5, "name": "أحمد", "phone": None, "address": None},
                      {"id": 7, "name": "محمود", "phone": None, "address": None}],
        "rep_ids": {1}, "custody_ids": {5},
        "banks": [{"id": 1, "name": "بنك أ", "address": None, "account_number": "100200", "iban": None, "swift": None},
                  {"id": 4, "name": "بنك ب", "address": None, "account_number": None, "iban": None, "swift": None}],
        "projects": [
            {"id": 146, "code": None, "customer_id": 93, "amount": 125400.0, "notes": None, "currency": "مصرى",
             "inclusive": "شامل", "doc_kind": "فاتورة", "name": "مشروع تجريبي"},
            {"id": 148, "code": "PRJ-01", "customer_id": 95, "amount": 79800.0, "notes": "ملاحظة",
             "currency": "دولار", "inclusive": "غير شامل", "doc_kind": "بيان", "name": None},
            {"id": 149, "code": "PRJ-01", "customer_id": None, "amount": -5.0, "notes": None, "currency": "يورو",
             "inclusive": None, "doc_kind": None, "name": None},
        ],
    }


def test_tax_text():
    assert [tax_text(v) for v in (200000001.0, 0.0, None, "", " 12 3 ", 7777)] == \
        ["200000001", None, None, None, "123", "7777"]


def test_import_master_like_dbitec(db):
    wipe_cash(db)
    old_bank_default = db.fetch_value("SELECT account_id FROM acc.default_accounts WHERE key = 'bank'")
    report = AccessImportService(db).import_master(fake())
    assert (report.customers, report.suppliers, report.employees, report.banks, report.projects, report.treasury) \
        == (3, 2, 3, 2, 3, True)
    cust = db.fetch_all("SELECT code, name_ar, tax_reg_no, email, notes, mobile, contact_person, access_id, "
                        "group_id FROM party.customers WHERE access_id IS NOT NULL ORDER BY access_id")
    assert [(c["code"], c["name_ar"], c["tax_reg_no"], c["access_id"]) for c in cust] == [
        ("1", "شركة ألفا", "200000001", 93), ("2", "شركة ألفا (2)", None, 94), ("3", "بيتا", None, 95)]
    assert cust[0]["email"] == "a@alpha.com" and cust[0]["contact_person"] == "م. علي"
    assert "الإيميل في الأكسس: مش إيميل" in cust[1]["notes"] and "200000001 (متكرر)" in cust[1]["notes"]
    assert {c["group_id"] for c in cust} == {db.fetch_value("SELECT id FROM party.customer_groups WHERE is_system")}
    sup = db.fetch_all("SELECT code, name_ar, tax_reg_no, is_active FROM party.suppliers WHERE access_id IS NOT NULL "
                       "ORDER BY access_id")
    assert [(s["code"], s["name_ar"], s["tax_reg_no"], s["is_active"]) for s in sup] == [
        ("SUB-001", "مورد ألف", "7777", True), ("SUB-002", "مورد قديم", None, False)]
    emp = db.fetch_all("SELECT code, name_ar, is_sales_rep, takes_custody FROM party.employees ORDER BY seq")
    assert [tuple(e.values()) for e in emp] == [("EMP-001", "محمود", True, False), ("EMP-002", "أحمد", False, True),
                                               ("EMP-003", "محمود (2)", False, False)]
    # الخزينة على 110101 (الحساب اللي في الدليل) ← الافتراضية
    trs = db.fetch_one("SELECT t.code, t.name_ar, a.code AS acc, t.owns_account FROM cash.treasuries t "
                       "JOIN acc.accounts a ON a.id = t.account_id")
    assert (trs["code"], trs["name_ar"], trs["acc"], trs["owns_account"]) == ("TRS-001", "الخزينة الرئيسية",
                                                                             "110101", False)
    # البنوك: حساب جديد تحت 1102 لكل واحد · «البنك الافتراضي» اتنقل على أول بنك
    banks = db.fetch_all("SELECT b.name_ar, ba.code, ba.account_number, ba.access_id, a.code AS acc, ba.owns_account "
                         "FROM cash.bank_accounts ba JOIN cash.banks b ON b.id = ba.bank_id "
                         "JOIN acc.accounts a ON a.id = ba.account_id ORDER BY ba.access_id")
    assert [(b["name_ar"], b["account_number"], b["access_id"], b["owns_account"]) for b in banks] == [
        ("بنك أ", "100200", 1, True), ("بنك ب", "ACCESS-4", 4, True)]
    assert all(b["acc"].startswith("1102") and b["acc"] != "1102" for b in banks)
    new_default = db.fetch_value("SELECT account_id FROM acc.default_accounts WHERE key = 'bank'")
    assert new_default != old_bank_default
    assert db.fetch_value("SELECT access_id FROM cash.bank_accounts WHERE account_id = %s", [new_default]) == 1
    # أوامر التوريد
    prj = db.fetch_all("SELECT p.code, p.name, c.access_id AS cust, p.amount, p.currency_code, p.tax_inclusive, "
                       "p.doc_kind, cc.code AS cc FROM acc.projects p LEFT JOIN party.customers c ON c.id = p.customer_id "
                       "JOIN acc.cost_centers cc ON cc.id = p.cost_center_id ORDER BY p.access_id")
    assert [tuple(p.values()) for p in prj] == [
        ("AMR-146", "مشروع تجريبي", 93, 125400, "EGP", True, "invoice", "23"),
        ("PRJ-01", "PRJ-01", 95, 79800, "USD", False, "statement", "23"),
        ("PRJ-01 (2)", "PRJ-01", None, 5, "EUR", True, "invoice", "23")]
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE record_label = "
                          "'نقل البيانات الأساسية من الأكسس'") == 1
    # التشغيل تاني: مفيش حاجة بتتكرر
    again = AccessImportService(db).import_master(fake())
    assert (again.customers, again.suppliers, again.employees, again.banks, again.projects, again.treasury) == \
        (0, 0, 0, 0, 0, False)
    assert again.skipped == {"موظفين": 3, "عملاء": 3, "موردين": 2, "بنوك": 2, "أوامر توريد": 3}


def test_existing_cash_kept_and_all_or_nothing(db):
    report = AccessImportService(db).import_master({**fake(), "projects": []})
    assert report.treasury is False                                  # «الخزينة الرئيسية» موجودة من السكريبتات
    bank_default = db.fetch_value("SELECT a.code FROM acc.default_accounts d JOIN acc.accounts a "
                                  "ON a.id = d.account_id WHERE d.key = 'bank'")
    assert bank_default == "110201"                                  # الافتراضي حساب بنكي فعلاً ← مابيتغيّرش
    bad = fake()
    bad["customers"] = [{"id": 500, "name": "جديد", "mobile": None, "address": None, "vat": None,
                         "contact": None, "email": None}]
    bad["projects"] = [{"id": -1, "code": "X", "customer_id": None, "amount": 0, "notes": None, "currency": None,
                        "inclusive": None, "doc_kind": None, "name": None}]      # رقم أكسس غلط ← القاعدة بترفض
    with pytest.raises(Exception):
        AccessImportService(db).import_master(bad)
    assert db.fetch_value("SELECT count(*) FROM party.customers WHERE access_id = 500") == 0


def test_tool_admin_session(db):
    SESSION.clear()
    start_admin_session(db)
    assert SESSION.is_admin and SESSION.can("cash.banks.create")
    SESSION.clear()
