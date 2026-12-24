"""اختبار نقل مستندات الأكسس (المرحلة 11 — ``AccessDocsImport``) — **ببيانات وهمية**: الترتيب الزمني (الشراء قبل
البيع في نفس اليوم) · من غير ضريبة · مستند لكل نوع مخزون (فاتورة / بيان) · السطر السالب = خصم · الصنف الممسوح
برّه · التاريخ الغلط ← 2026 · السنين 2024/2025 بتتعمل · أمر توريد عميل تاني بيتشال · النقدي من الخزينة · المرتجعات ·
التشغيل مرتين."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_import_docs import AccessDocsImport, as_int, fix_date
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
    for aid, name in ((10, "كابل"), (11, "لمبة")):
        temp_db.execute("INSERT INTO inv.items (seq, name, unit_id, tax_code_id, access_id) VALUES "
                        "((SELECT coalesce(max(seq), 0) + 1 FROM inv.items), %s, (SELECT id FROM inv.units WHERE "
                        "is_default), (SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), %s)", [name, aid])
    temp_db.execute("UPDATE inv.items SET is_active = false WHERE access_id = 11")      # موقوف ← يتنقل برضه
    AccessImportService(temp_db).import_master({
        "customers": [{"id": 1, "name": "عميل أ"}, {"id": 2, "name": "عميل ب"}],
        "suppliers": [{"id": 5, "name": "مورد أ"}], "employees": [{"id": 3, "name": "مندوب"}],
        "rep_ids": {3}, "custody_ids": set(), "banks": [],
        "projects": [{"id": 50, "code": "IC-1", "customer_id": 1, "amount": 0, "name": "مشروع"}]})
    yield temp_db
    SESSION.clear()


def D(y, m, d):
    return dt.datetime(y, m, d)


def fake() -> dict:
    return {
        "purchase": [
            {"id": 1, "inv_date": D(2024, 8, 1), "party_id": 5, "op_type1": "أجل", "kind": "فاتورة", "project": None,
             "e_invoice": "E-1", "notes": None, "lines": [
                 {"id": 1, "item_id": 10, "qty": 10.0, "unit_price": 100.123456789, "kind": "فاتورة"},
                 {"id": 2, "item_id": 11, "qty": 4.0, "unit_price": 50.0, "kind": "بيان"},
                 {"id": 3, "item_id": 10, "qty": 1.0, "unit_price": -1.0, "kind": "فاتورة"},       # خصم
                 {"id": 4, "item_id": 999, "qty": 1.0, "unit_price": 7.0, "kind": "فاتورة"}]},     # صنف ممسوح
            {"id": 2, "inv_date": None, "party_id": 5, "op_type1": "أجل", "kind": None, "lines": []},
        ],
        "sales": [
            {"id": 7, "inv_date": D(2024, 8, 1), "party_id": 1, "op_type1": "نقدى", "kind": "فاتورة",
             "project": "50", "employee": 3, "e_invoice": None, "notes": "ملاحظة", "lines": [
                 {"id": 1, "item_id": 10, "qty": 2.0, "unit_price": 150.0, "kind": "فاتورة0",
                  "cost": 100.023}]},
            {"id": 8, "inv_date": D(2030, 3, 15), "party_id": 2, "op_type1": "أجل", "kind": None,
             "project": 50, "employee": None, "lines": [
                 {"id": 2, "item_id": 11, "qty": 1.0, "unit_price": 80.0, "kind": None, "cost": 50.0},
                 {"id": 3, "item_id": 10, "qty": 0.0, "unit_price": 80.0, "kind": None}]},
        ],
        "sales_return": [{"id": 3, "inv_date": D(2025, 1, 5), "party_id": 2, "op_type1": "أجل", "kind": None,
                          "project": None, "lines": [{"id": 1, "item_id": 10, "qty": 1.0, "unit_price": 150.0,
                                                      "kind": "بيان", "cost": 100.0}]}],
        "purchase_return": [{"id": 4, "inv_date": D(2025, 2, 1), "party_id": 5, "op_type1": "نقدى", "kind": "بيان",
                             "project": None, "lines": [{"id": 1, "item_id": 11, "qty": 1.0, "unit_price": 45.0,
                                                         "kind": "بيان", "cost": 50.0}]}],
    }


def test_helpers():
    assert fix_date(D(2031, 12, 24)) == (dt.date(2026, 12, 24), True)
    assert fix_date(dt.date(2025, 1, 2)) == (dt.date(2025, 1, 2), False)
    assert [as_int(v) for v in ("50", 50.0, "نص مش رقم", None, "")] == [50, 50, None, None, None]


def test_import_documents(db):
    report = AccessDocsImport(db).run(fake())
    assert report.years_created == ["2025", "2024"]
    assert report.posted == {"purchase": 2, "sales": 2, "sales_return": 1, "purchase_return": 1}
    assert report.access_docs == {"purchase": 1, "sales": 2, "sales_return": 1, "purchase_return": 1}
    assert report.split == 1 and report.discounts == 1 and report.deleted_items == [999]
    assert len(report.redated) == 1 and len(report.project_dropped) == 1
    assert any("صنف ممسوح" in x for x in report.dropped_lines) and any("كمية" in x for x in report.dropped_lines)
    assert any("مشتريات 2 (من غير تاريخ)" in x for x in report.not_imported)
    pur = db.fetch_all("SELECT stock_kind, total_amount, vat_amount, discount_amount, e_invoice_no, status "
                       "FROM purch.purchase_invoices WHERE access_id = 1 ORDER BY stock_kind")
    assert [(p["stock_kind"], p["total_amount"], p["vat_amount"], p["status"]) for p in pur] == [
        ("invoice", Decimal("1000.23"), Decimal("0.00"), "posted"), ("statement", Decimal("200.00"), 0, "posted")]
    assert pur[0]["discount_amount"] == Decimal("1.00") and pur[0]["e_invoice_no"] == "E-1"
    sale = db.fetch_one("SELECT s.invoice_date, s.pay_kind, s.total_amount, s.vat_amount, p.code AS prj, "
                        "e.name_ar AS emp FROM sales.sales_invoices s LEFT JOIN acc.projects p ON p.id = s.project_id "
                        "LEFT JOIN party.employees e ON e.id = s.employee_id WHERE s.access_id = 7")
    assert (sale["pay_kind"], sale["total_amount"], sale["vat_amount"], sale["prj"], sale["emp"]) == \
        ("cash", Decimal("300.00"), Decimal("0.00"), "IC-1", "مندوب")
    other = db.fetch_one("SELECT invoice_date, project_id, stock_kind FROM sales.sales_invoices WHERE access_id = 8")
    assert other == {"invoice_date": dt.date(2026, 3, 15), "project_id": None, "stock_kind": "invoice"}
    # تكلفة كل سطر بيع من الأكسس (price5) · الصنف الموقوف رجع موقوف
    assert [r["layer_cost"] for r in db.fetch_all("SELECT l.layer_cost FROM sales.sales_invoice_lines l JOIN "
            "sales.sales_invoices s ON s.id = l.invoice_id ORDER BY s.access_id")] == [Decimal("100.023"), Decimal(50)]
    back = db.fetch_one("SELECT l.unit_cost, l.stock_kind FROM sales.sales_return_lines l")          # والمرتجع كمان
    assert (back["unit_cost"], back["stock_kind"]) == (Decimal(100), "statement")
    assert db.fetch_value("SELECT unit_cost FROM purch.purchase_return_lines") == 50
    assert db.fetch_value("SELECT is_active FROM inv.items WHERE access_id = 11") is False
    unbalanced = db.fetch_value("SELECT count(*) FROM acc.journal_entries e WHERE status = 'posted' AND "
                                "(SELECT sum(debit) - sum(credit) FROM acc.journal_lines WHERE entry_id = e.id) <> 0")
    assert unbalanced == 0
    assert db.fetch_value("SELECT count(*) FROM acc.journal_lines l JOIN acc.accounts a ON a.id = l.account_id "
                          "WHERE a.role_code IN ('vat_in', 'vat_out')") == 0                       # من غير ضريبة
    again = AccessDocsImport(db).run(fake())
    assert again.posted == {} and again.skipped_done == 5
