"""اختبار نقل سندات وشيكات الأكسس المدفوعة (المرحلة 11 — ``AccessCashImport``) — **ببيانات وهمية**: قبض كاش ← سند قبض
(متوزّع على الفواتير اللي قبله بس) · صرف لعميل / قبض من مورد ← قيد · صرف لمورد ← سند صرف · شيك عميل / مورد مدفوع ←
سند في البنك (التاريخ الفاضي ← تاريخ الصرف) · غير المدفوع مابيتنقلش هنا · الأرصدة زي كشف الأكسس · التشغيل مرتين."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_import_cash import AccessCashImport
from app.services.access_import_docs import AccessDocsImport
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
    temp_db.execute("INSERT INTO inv.items (seq, name, unit_id, tax_code_id, access_id) VALUES (1, 'كابل', "
                    "(SELECT id FROM inv.units WHERE is_default), (SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), 10)")
    AccessImportService(temp_db).import_master({
        "customers": [{"id": 1, "name": "عميل أ"}], "suppliers": [{"id": 5, "name": "مورد أ"}],
        "employees": [], "banks": [{"id": 2, "name": "بنك أ", "account_number": "300400"}], "projects": []})
    AccessDocsImport(temp_db).run({
        "purchase": [{"id": 1, "inv_date": dt.datetime(2026, 1, 5), "party_id": 5, "op_type1": "أجل",
                      "kind": "فاتورة", "lines": [{"id": 1, "item_id": 10, "qty": 10, "unit_price": 100}]}],
        "sales": [{"id": 1, "inv_date": dt.datetime(2026, 1, 10), "party_id": 1, "op_type1": "أجل",
                   "kind": "فاتورة", "lines": [{"id": 1, "item_id": 10, "qty": 5, "unit_price": 300,
                                                  "cost": 100}]}]})
    yield temp_db
    SESSION.clear()


def fake() -> dict:
    d = dt.datetime
    return {
        "sanadQapd": [
            {"id": 1, "san_id": 77, "sanad_date": d(2026, 1, 3), "cus_id": 1, "amount": 100.0, "data": "مقدم",
             "notes": None, "type_of_paument": 2},                                     # قبل الفاتورة ← مش متوزّع
            {"id": 2, "san_id": None, "sanad_date": d(2026, 1, 12), "cus_id": 1, "amount": 400.0, "data": None,
             "notes": None, "type_of_paument": 2},
            {"id": 3, "san_id": None, "sanad_date": d(2026, 1, 13), "cus_id": 1, "amount": 50.0, "data": "رد",
             "notes": None, "type_of_paument": 1}],                                     # صرف لعميل ← قيد
        "sanadpaid": [
            {"id": 1, "san_id": None, "sanad_date": d(2026, 1, 6), "res_id": 5, "amount": 300.0, "data": None,
             "notes": None, "type_of_paument": 1},
            {"id": 2, "san_id": None, "sanad_date": d(2026, 1, 7), "res_id": 5, "amount": 20.0, "data": None,
             "notes": None, "type_of_paument": 2}],                                     # قبض من مورد ← قيد
        "shikatCus": [
            {"id": 1, "sanad_date": None, "datesarf": d(2026, 1, 20), "cus_id": 1, "amount1": 200.0,
             "type1": "مدفوع", "BAnk": 2, "TypeHar": "شيك", "NumberSH": "123"},
            {"id": 2, "sanad_date": d(2026, 1, 21), "datesarf": None, "cus_id": 1, "amount1": 999.0,
             "type1": "غير مدفوع", "BAnk": 2, "TypeHar": "شيك", "NumberSH": "124"}],
        "shikatres": [
            {"id": 1, "sanad_date": d(2026, 1, 22), "datesarf": None, "res_id": 5, "amount1": 250.0,
             "type1": "مدفوع", "BAnk": 2, "TypeHar": "تحويل", "NumberSH": None}],
    }


def balance(db, role, party_col, party):
    return db.fetch_value(f"SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l JOIN "
                          f"acc.journal_entries e ON e.id = l.entry_id WHERE e.status = 'posted' AND l.{party_col} = %s",
                          [party])


def test_import_cash(db):
    report = AccessCashImport(db).run(fake())
    assert report.done == {"receipt": 3, "je_customer": 1, "payment": 2, "je_supplier": 1}
    assert report.allocated == Decimal("1150.00")       # البيع: 400 + الشيك 200 · الشراء: 300 + التحويل 250
    cust = db.fetch_value("SELECT id FROM party.customers WHERE access_id = 1")
    sup = db.fetch_value("SELECT id FROM party.suppliers WHERE access_id = 5")
    # زي كشف الأكسس: بيع 1500 − قبض 100 − 400 + صرف 50 − شيك 200 = 850 · المورد: 1000 − 300 + 20 − 250 = 470
    assert balance(db, "customers", "customer_id", cust) == Decimal("850.00")
    assert balance(db, "suppliers", "supplier_id", sup) == Decimal("-470.00")
    first = db.fetch_one("SELECT paper_no, (SELECT count(*) FROM cash.receipt_allocations a WHERE a.customer_receipt_id = r.id) "
                         "AS n FROM cash.customer_receipts r WHERE access_ref = 'sanadQapd:1'")
    assert first == {"paper_no": "77", "n": 0}                      # قبل الفاتورة ← دفعة مقدمة
    bank = db.fetch_one("SELECT voucher_date, source_kind FROM cash.customer_receipts WHERE access_ref = 'shikatCus:1'")
    assert bank == {"voucher_date": dt.date(2026, 1, 20), "source_kind": "bank"}
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE access_ref LIKE 'sanad%%' "
                          "AND status = 'posted'") == 2
    again = AccessCashImport(db).run(fake())
    assert again.done == {} and again.skipped_done == 7


def test_cash_head_fix_like_access(db):
    """فاتورة نقدي الخزينة دفعت فيها إجمالي الرأس (أقل من الأصناف) ← الفرق يرجع الخزينة ويفضل على المورد."""
    from app.services.access_import_cash import AccessCashFix
    AccessDocsImport(db).run({
        "purchase": [{"id": 9, "inv_date": dt.datetime(2026, 2, 1), "party_id": 5, "op_type1": "نقدى",
                      "kind": "بيان", "lines": [{"id": 9, "item_id": 10, "qty": 10, "unit_price": 100}]}],
        "sales": [{"id": 9, "inv_date": dt.datetime(2026, 2, 2), "party_id": 1, "op_type1": "نقدى",
                   "kind": "بيان", "lines": [{"id": 9, "item_id": 10, "qty": 1, "unit_price": 150, "cost": 100}]}]})
    sup = db.fetch_value("SELECT id FROM party.suppliers WHERE access_id = 5")
    cust = db.fetch_value("SELECT id FROM party.customers WHERE access_id = 1")
    before_s = balance(db, "suppliers", "supplier_id", sup)
    before_c = balance(db, "customers", "customer_id", cust)
    heads = {"purchase": {9: Decimal("800.00"), 1: Decimal("1000.00")}, "sales": {9: Decimal("150.00")}}
    report = AccessCashFix(db).run(heads)
    assert report.done == {"je_supplier": 1}                         # البيع إجماليه مطابق ← مفيش تصحيح
    assert balance(db, "suppliers", "supplier_id", sup) - before_s == Decimal("-200.00")   # 200 لسه للمورد
    assert balance(db, "customers", "customer_id", cust) == before_c
    treasury = db.fetch_value("SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l JOIN "
                              "acc.journal_entries e ON e.id = l.entry_id WHERE e.status = 'posted' AND "
                              "e.access_ref = 'cashfix:purchaseHead:9' AND l.account_id = (SELECT account_id FROM "
                              "cash.treasuries ORDER BY seq LIMIT 1)")
    assert treasury == Decimal("200.00")
    again = AccessCashFix(db).run(heads)
    assert again.done == {} and again.skipped_done == 1
