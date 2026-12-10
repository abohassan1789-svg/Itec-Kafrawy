"""اختبار نقل المصروفات والعهد من الأكسس (المرحلة 11 — ``AccessExpensesImport``) — **ببيانات وهمية**: النوع 1–10 ←
الأنواع الموجودة · 11–21 ← أنواع جديدة بحسابات جديدة (العمولات تحت 53) · من غير نوع ← «مصاريف عامة» · أمر التوريد من
البيان (والرقم المتكرر مابيتربطش) · صرف عهدة ← تسوية (مصروف · ضيافة · رد للخزينة) · التشغيل مرتين."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_import_expenses import AccessExpensesImport
from app.services.access_import_service import AccessImportService
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService


@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2026', '2026-01-01', '2026-12-31')")
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    temp_db.execute("UPDATE acc.accounts SET requires_cost_center = true WHERE id = (SELECT account_id FROM "
                    "exp.expense_types WHERE seq = 4)")
    AccessImportService(temp_db).import_master({
        "customers": [{"id": 1, "name": "عميل أ"}], "suppliers": [], "banks": [],
        "employees": [{"id": 5, "name": "موظف العهدة"}], "rep_ids": set(), "custody_ids": {5},
        "projects": [{"id": 1, "code": "IC99-001", "customer_id": 1, "amount": 0, "name": "مشروع"},
                     {"id": 2, "code": "IC99-002", "customer_id": 1, "amount": 0, "name": "أ"},
                     {"id": 3, "code": "IC99-002", "customer_id": 1, "amount": 0, "name": "ب"}]})
    yield temp_db
    SESSION.clear()


def fake() -> dict:
    d = dt.datetime
    return {
        "expen": [
            {"id": 1, "d": d(2026, 1, 28), "Amount": 300.0, "data": "فاتورة كهرباء", "type12": "شركة الكهرباء",
             "TypeEXP": 1, "NumberEx": 10},
            {"id": 2, "d": d(2026, 1, 29), "Amount": 2500.0, "data": "عمولة مشروع - ic99-001", "type12": "وسيط",
             "TypeEXP": 11, "NumberEx": None},
            {"id": 3, "d": d(2026, 1, 30), "Amount": 50.0, "data": "عمولة IC99-002", "type12": None,
             "TypeEXP": 11, "NumberEx": None},                                 # رقم متكرر ← من غير أمر
            {"id": 4, "d": d(2026, 2, 1), "Amount": 598.5, "data": "فاتورة", "type12": None, "TypeEXP": None,
             "NumberEx": None},
            {"id": 5, "d": d(2026, 2, 2), "Amount": 0.0, "data": "فاضي", "type12": None, "TypeEXP": 2,
             "NumberEx": None},
            {"id": 6, "d": d(2026, 2, 3), "Amount": 100.0, "data": "صيانة", "type12": None, "TypeEXP": 4,
             "NumberEx": None}],                                             # حسابه بيطلب مركز ← «مصاريف عامة»
        "Tb3hoda": [{"id": 1, "date123": d(2026, 8, 1), "Emp_id": 5, "Amount": 3000.0, "bian": "عهدة لشراء كابلات"}],
        "TbTAswia": [
            {"id": 1, "date123": d(2026, 8, 1), "Emp_id": 5, "Amount": 1975.0, "bian": "شراء كابلات", "AmountADD": 0},
            {"id": 2, "date123": d(2026, 8, 2), "Emp_id": 5, "Amount": 780.0, "bian": "مصاريف ضيافه", "AmountADD": 0},
            {"id": 3, "date123": d(2026, 8, 2), "Emp_id": 5, "Amount": 245.0,
             "bian": "تم رد باقي العهده الي الخزينة", "AmountADD": 0}],
    }


def test_import_expenses_and_custody(db):
    report = AccessExpensesImport(db).run(fake())
    assert (report.expenses, report.expenses_total, report.linked_projects) == (5, Decimal("3548.50"), 1)
    assert report.moved_to_general == ["expen:6"]
    assert len(report.types_created) == 11 and (report.disbursements, report.settlements) == (1, 3)
    assert report.not_imported == ["expen:5 (مبلغ)"]
    rows = db.fetch_all("SELECT e.access_ref, t.name_ar, a.code AS acc, p.code AS prj, e.payee, e.status "
                        "FROM exp.expenses e JOIN exp.expense_types t ON t.id = e.expense_type_id "
                        "JOIN acc.accounts a ON a.id = t.account_id "
                        "LEFT JOIN exp.expense_allocations x ON x.expense_id = e.id "
                        "LEFT JOIN acc.projects p ON p.id = x.project_id ORDER BY e.access_ref")
    got = {r["access_ref"]: (r["name_ar"], r["prj"], r["status"]) for r in rows}
    assert got == {"expen:1": ("كهرباء", None, "posted"), "expen:2": ("عمولات", "IC99-001", "posted"),
                   "expen:3": ("عمولات", None, "posted"), "expen:4": ("مصاريف عامة", None, "posted"),
                   "expen:6": ("مصاريف عامة", None, "posted")}
    assert next(r["acc"] for r in rows if r["access_ref"] == "expen:2").startswith("53")
    # العهدة اتقفلت: 1975 + 780 مصروف و245 رجعوا الخزينة
    assert db.fetch_value("SELECT count(*) FROM cash.custody_settlements WHERE status = 'posted'") == 3
    custody = db.fetch_value("SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l "
                             "JOIN acc.journal_entries e ON e.id = l.entry_id JOIN acc.accounts a ON a.id = l.account_id "
                             "WHERE e.status = 'posted' AND a.role_code = 'custody'")
    assert custody == 0
    again = AccessExpensesImport(db).run(fake())
    assert again.expenses == 0 and again.skipped_done == 9 and again.types_created == []
