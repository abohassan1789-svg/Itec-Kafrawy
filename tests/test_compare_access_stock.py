"""المطابقة بعد نقل الأكسس (``app/tools/compare_access_stock.py``) — **ببيانات وهمية**: رصيد كل (صنف + نوع + تكلفة) قصاد
«Q-store» وسبب كل فرق · اللي مالوش سبب بيظهر لوحده · أرصدة الأطراف والخزينة والبنوك والربح قصاد قاعدة تانية."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_compare_service import AccessCompareService
from app.services.access_import_docs import AccessDocsImport
from app.services.access_import_finish import AccessImportFinish
from app.services.access_import_service import AccessImportService
from app.services.access_import_stock import AccessStockImport
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.permissions_sync_service import PermissionsSyncService


def day(y, m, d):
    return dt.datetime(y, m, d)


DOCS = {
    "purchase": [{"id": 1, "inv_date": day(2025, 1, 5), "party_id": 5, "op_type1": "أجل", "kind": "فاتورة", "lines": [
        {"id": 1, "item_id": 10, "qty": 10, "unit_price": 100.0}, {"id": 2, "item_id": 11, "qty": 5, "unit_price": 40.0}]},
        {"id": 2, "inv_date": day(2025, 1, 6), "party_id": 5, "op_type1": "أجل", "kind": "فاتورة", "lines": [
            {"id": 3, "item_id": 11, "qty": 10, "unit_price": 50.0}, {"id": 4, "item_id": 11, "qty": 1, "unit_price": -20.0}]}],
    "sales": [{"id": 1, "inv_date": day(2025, 2, 5), "party_id": 1, "op_type1": "نقدى", "kind": "فاتورة", "lines": [
        {"id": 1, "item_id": 10, "qty": 4, "unit_price": 150.0, "kind": "فاتورة", "cost": 100.0},
        {"id": 2, "item_id": 11, "qty": 3, "unit_price": 90.0, "kind": "فاتورة", "cost": 50.0},
        {"id": 3, "item_id": 10, "qty": 2, "unit_price": 150.0, "kind": "فاتورة", "cost": 70.0}]}]}
STOCK = {"3hoda": [{"id": 1, "d": day(2026, 4, 1), "item": 10, "qty": 1, "kind": None, "cost": None},
                   {"id": 2, "d": day(2026, 4, 1), "item": 999, "qty": -2, "kind": None, "cost": None}]}      # صنف ممسوح
# نفس اللي استعلام الأكسس كان هيطلّعه للبيانات دي: (الصنف، النوع، السعر، الرصيد)
Q_STORE = [(10, "فاتورة", 100.0, 6.0), (10, "فاتورة", 70.0, -2.0), (10, None, None, 1.0), (11, "فاتورة", 40.0, 5.0),
           (11, "فاتورة", 50.0, 7.0), (11, "فاتورة", -20.0, 1.0), (999, None, None, -2.0)]          # فروق 3hoda بتتعدّ حتى للصنف الممسوح


@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2026', '2026-01-01', '2026-12-31')")
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    for seq, aid in ((1, 10), (2, 11)):
        temp_db.execute("INSERT INTO inv.items (seq, name, unit_id, tax_code_id, access_id) VALUES (%s, %s, (SELECT id FROM "
                        "inv.units WHERE is_default), (SELECT id FROM acc.tax_codes WHERE code = 'VAT14'), %s)",
                        [seq, f"صنف {aid}", aid])
    AccessImportService(temp_db).import_master({"customers": [{"id": 1, "name": "عميل"}], "suppliers": [
        {"id": 5, "name": "مورد"}], "employees": [], "banks": [{"id": 1, "name": "بنك", "balance": 0}], "projects": []})
    AccessDocsImport(temp_db).run(DOCS)
    AccessStockImport(temp_db).run(STOCK)
    yield temp_db
    SESSION.clear()


def test_every_difference_has_a_reason(db):
    result = AccessCompareService(db).stock(DOCS, STOCK, Q_STORE)
    rows = {(r["access_id"], r["kind"], r["cost"]): r for r in result["rows"]}
    same = rows[(10, "invoice", D(100))]
    assert (same["access"], same["program"], same["reasons"]) == (6, 7, ["no_cost"])       # الجرد اللي من غير سعر
    assert (rows[(10, None, D(0))]["access"], rows[(10, None, D(0))]["program"]) == (1, 0)
    assert rows[(11, "invoice", D(50))]["program"] == 0 and rows[(11, "invoice", D(50))]["reasons"] == ["discount"]
    assert (rows[(11, "invoice", D(48))]["access"], rows[(11, "invoice", D(48))]["program"]) == (0, 7)
    assert rows[(11, "invoice", D(-20))]["reasons"] == ["discount_line"]
    assert rows[(10, "invoice", D(70))]["diff"] == 0
    assert rows[(999, None, D(0))]["reasons"] == ["deleted"]
    assert result["same"] == 2 and result["unexplained"] == []
    assert [(r["access_id"], r["cost"], r["program"]) for r in result["negatives"]] == [(10, 70, -2)]
    assert result["access_negatives"] == 2
    assert [(i["access_id"], i["access"], i["program"]) for i in result["items"]] == [
        (11, 13, 12), (999, -2, 0)]   # الصنف كله


def test_movement_without_a_reason_is_shown(db):
    broken = [r if r[2] != 40.0 else (11, "فاتورة", 40.0, 9.0) for r in Q_STORE]
    result = AccessCompareService(db).stock(DOCS, STOCK, broken)
    assert [(r["access_id"], r["cost"]) for r in result["unexplained"]] == [(11, 40)]


def test_planned_layer_missing_from_the_program_is_not_explained(db):
    """شراء بخصم مااتنقلش: سعر الأكسس شكله متفسّر بالخصم، بس التكلفة بعد الخصم مش موجودة في البرنامج."""
    lost = {"id": 7, "inv_date": day(2025, 1, 7), "party_id": 5, "op_type1": "أجل", "kind": "فاتورة", "lines": [
        {"id": 70, "item_id": 10, "qty": 10, "unit_price": 200.0}, {"id": 71, "item_id": 10, "qty": 1, "unit_price": -100.0}]}
    result = AccessCompareService(db).stock({**DOCS, "purchase": [*DOCS["purchase"], lost]}, STOCK, [
        *Q_STORE, (10, "فاتورة", 200.0, 10.0), (10, "فاتورة", -100.0, 1.0)])
    assert [(r["access_id"], r["cost"], r["planned"]) for r in result["unexplained"]] == [(10, 190, 10)]


def test_books_against_another_database(db):
    service = AccessCompareService(db)
    before = service.books()
    assert [(r["type"], r["balance"]) for r in before["balances"]] == [
        ("supplier", D("-1680.00")), ("treasury", D("1170.00"))]
    assert before["profit"]["2025"]["revenue"] == D("1170.00") and before["profit"]["2025"]["cogs"] == D("684.00")
    assert service.differences(before, service.books()) == []
    changed = {**before, "balances": [{**r, "balance": r["balance"] + 1} if r["type"] == "treasury" else r
                                      for r in before["balances"]]}
    assert [(d["type"], d["before"], d["after"]) for d in service.differences(changed, before)] == [
        ("treasury", D("1171.00"), D("1170.00"))]


def test_books_leave_out_documents_made_in_the_program(db):
    full = AccessCompareService(db).books()
    with db.atomic() as tx:
        tx.execute("SET LOCAL session_replication_role = replica")
        tx.execute("UPDATE sales.sales_invoices SET access_id = NULL")
    left = AccessCompareService(db).books(access_only=True)
    assert [r["type"] for r in left["balances"]] == ["supplier"] and len(full["balances"]) == 2


def test_finish_books_cost_differences_then_closes_old_years(db):
    """اللي بيصفّر الطبقة بياخد قرش التقريب (1.00 = 0.33 + 0.33 + 0.34). بيع جديد بتاريخ أقدم بيغيّر مين الأخير ← فرق لازم
    يتقيّد قبل الإقفال."""
    def sale(aid, on):
        return {"id": aid, "inv_date": day(2025, 6, on), "party_id": 1, "op_type1": "أجل", "kind": "بيان", "lines": [
            {"id": aid * 10, "item_id": 10, "qty": 1, "unit_price": 5, "kind": "بيان", "cost": 0.333333}]}

    AccessDocsImport(db).run({
        "purchase": [{"id": 9, "inv_date": day(2025, 3, 1), "party_id": 5, "op_type1": "أجل", "kind": "بيان",
                      "lines": [{"id": 90, "item_id": 10, "qty": 3, "unit_price": 0.333333}]}],
        "sales": [sale(91, 8), sale(92, 9), sale(93, 10)]})
    AccessDocsImport(db).run({"sales": [sale(94, 1)]})
    finish = AccessImportFinish(db)
    made = finish.book_cost_differences()
    assert sorted(m["amount"] for m in made) == [D("-0.01"), D("0.01")]
    assert {r["adj_date"] for r in db.fetch_all("SELECT adj_date FROM inv.cost_adjustments")} == {
        dt.date(2025, 6, 9), dt.date(2025, 6, 10)}                                       # كل فرق بتاريخ مستنده
    assert [c["year_code"] for c in finish.close_years()] == ["2025"]                   # السنة الشغالة بتفضل مفتوحة
    assert db.fetch_value("SELECT status FROM core.fiscal_years WHERE year_code = '2026'") == "open"
    assert finish.close_years() == [] and finish.book_cost_differences() == []
