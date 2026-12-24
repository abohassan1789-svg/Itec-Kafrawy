"""اختبار نقل تسويات الجرد من الأكسس (المرحلة 11 — ``AccessStockImport``) — **ببيانات وهمية**: Gard2 ← تسوية مباشرة
واحدة بتاريخ 2026-03-24 (المتكرر بيتجمع · النوع بيان / فاتورة) · 3hoda ← تسوية لكل تاريخ · الصنف الممسوح بيتساب ·
الموقوف بيتنقل ويرجع موقوف · القيد على 5205 · التشغيل مرتين."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.access_import_docs import AccessDocsImport
from app.services.access_import_service import AccessImportService
from app.services.access_import_stock import AccessStockImport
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
    for seq, aid in ((1, 10), (2, 11)):
        temp_db.execute("INSERT INTO inv.items (seq, name, unit_id, tax_code_id, access_id) VALUES (%s, %s, "
                        "(SELECT id FROM inv.units WHERE is_default), (SELECT id FROM acc.tax_codes WHERE code = "
                        "'VAT14'), %s)", [seq, f"صنف {aid}", aid])
    temp_db.execute("UPDATE inv.items SET is_active = false WHERE access_id = 11")
    AccessImportService(temp_db).import_master({"customers": [], "suppliers": [{"id": 5, "name": "مورد أ"}],
                                                "employees": [], "banks": [], "projects": []})
    AccessDocsImport(temp_db).run({"purchase": [
        {"id": 1, "inv_date": dt.datetime(2026, 1, 5), "party_id": 5, "op_type1": "أجل", "kind": "فاتورة",
         "lines": [{"id": 1, "item_id": 10, "qty": 10, "unit_price": 100}]},
        {"id": 2, "inv_date": dt.datetime(2026, 1, 6), "party_id": 5, "op_type1": "أجل", "kind": "فاتورة",
         "lines": [{"id": 2, "item_id": 10, "qty": 4, "unit_price": 100}]}]})            # «وهمي» في الأكسس
    yield temp_db
    SESSION.clear()


def fake() -> dict:
    return {
        "virtual": [2],
        "Gard2": [{"id": 1, "item": 10, "qty": -2.0, "kind": "فاتورة", "cost": 100.0},
                  {"id": 2, "item": 10, "qty": -1.0, "kind": "فاتورة", "cost": 100.0},
                  {"id": 3, "item": 11, "qty": 4.0, "kind": "بيان", "cost": 25.0},
                  {"id": 4, "item": 999, "qty": 1.0, "kind": "فاتورة", "cost": 5.0}],
        "3hoda": [{"id": 7, "d": dt.datetime(2026, 4, 6), "item": 10, "qty": 1.0, "kind": None, "cost": 0.0},
                  {"id": 8, "d": dt.datetime(2026, 4, 7), "item": 10, "qty": -2.0, "kind": "فاتورة", "cost": 0.0}],
    }


def test_import_stock_adjustments(db):
    report = AccessStockImport(db).run(fake())
    assert (report.transfers, report.counts, report.lines, report.deleted_items) == (1, 3, 4, {999})
    virtual = db.fetch_value("SELECT coalesce(sum(b.qty), 0) FROM inv.stock_balances b JOIN inv.warehouses w "
                             "ON w.id = b.warehouse_id WHERE w.is_virtual")
    assert virtual == Decimal("4")
    counts = db.fetch_all("SELECT access_ref, count_date, count_type, status FROM inv.stock_counts ORDER BY count_date")
    assert [(c["access_ref"], c["count_date"], c["count_type"], c["status"]) for c in counts] == [
        ("Gard2", dt.date(2026, 3, 24), "direct", "posted"), ("3hoda:2026-04-06", dt.date(2026, 4, 6), "direct", "posted"),
        ("3hoda:2026-04-07", dt.date(2026, 4, 7), "direct", "posted")]
    qty = {(r["access_id"], r["stock_kind"]): r["qty"] for r in db.fetch_all(
        "SELECT i.access_id, b.stock_kind, sum(b.qty) AS qty FROM inv.stock_balances b JOIN inv.items i "
        "ON i.id = b.item_id JOIN inv.warehouses w ON w.id = b.warehouse_id WHERE NOT w.is_virtual GROUP BY 1, 2")}
    assert qty[(10, "invoice")] == Decimal("6") and qty[(11, "statement")] == Decimal("4")     # 10 − 3 + 1 − 2
    assert db.fetch_value("SELECT is_active FROM inv.items WHERE access_id = 11") is False
    adj = db.fetch_value("SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l JOIN acc.journal_entries e "
                         "ON e.id = l.entry_id JOIN acc.accounts a ON a.id = l.account_id WHERE e.status = 'posted' "
                         "AND a.code = '5205'")
    assert adj == Decimal("300.00")          # عجز 3×100 + 2×100 − زيادة 1×100 − زيادة البيان 4×25
    again = AccessStockImport(db).run(fake())
    assert again.counts == 0 and again.skipped_done == 4


def test_adjustment_keeps_every_cost_as_it_is(db):
    """التكلفة بـ 6 كسور زي سطور الشراء (4 كانت بتعمل سعر تاني)، والصنف اللي ليه سعرين بيتوزّع عليهم."""
    AccessDocsImport(db).run({"purchase": [
        {"id": 3, "inv_date": dt.datetime(2026, 1, 7), "party_id": 5, "op_type1": "أجل", "kind": "فاتورة",
         "lines": [{"id": 3, "item_id": 10, "qty": 3, "unit_price": 33.333333}]}]})
    AccessStockImport(db).run({"Gard2": [
        {"id": 1, "item": 10, "qty": -1.0, "kind": "فاتورة", "cost": 33.333333},
        {"id": 2, "item": 10, "qty": -2.0, "kind": "فاتورة", "cost": 100.0}]})
    left = db.fetch_all("SELECT s.cost, s.qty FROM inv.stock_layers s JOIN inv.items i ON i.id = s.item_id "
                        "WHERE i.access_id = 10 ORDER BY s.cost")
    assert [(r["cost"], r["qty"]) for r in left] == [(Decimal("33.333333"), 2), (Decimal(100), 12)]


def test_zero_total_adjustment_moves_between_costs(db):
    """+5 بـ 120 و−5 بـ 100 (مجموعهم صفر) كانت بتتشال ساكتة ← مستندين في نفس اليوم: الزيادة وبعدها العجز."""
    report = AccessStockImport(db).run({"Gard2": [
        {"id": 1, "item": 10, "qty": 5.0, "kind": "فاتورة", "cost": 120.0},
        {"id": 2, "item": 10, "qty": -5.0, "kind": "فاتورة", "cost": 100.0},
        {"id": 3, "item": 11, "qty": 2.0, "kind": "بيان", "cost": 30.0},
        {"id": 4, "item": 11, "qty": -2.0, "kind": "بيان", "cost": 30.0}]})
    left = {(r["access_id"], r["cost"]): r["qty"] for r in db.fetch_all(
        "SELECT i.access_id, s.cost, s.qty FROM inv.stock_layers s JOIN inv.items i ON i.id = s.item_id")}
    assert left == {(10, Decimal(100)): 9, (10, Decimal(120)): 5}
    assert [r["access_ref"] for r in db.fetch_all("SELECT access_ref FROM inv.stock_counts ORDER BY id")] == \
        ["Gard2", "Gard2:-"]
    assert report.cancelled == ["Gard2 صنف 11 (30)"]                       # نفس السعر وعكس بعض ← مالهاش أثر، بس مكتوبة
    assert any("Gard2 صنف 11" in line for line in report.lines_text())
    assert AccessStockImport(db).run({"Gard2": [{"id": 1, "item": 10, "qty": 5.0, "kind": "فاتورة", "cost": 120.0},
                                                {"id": 2, "item": 10, "qty": -5.0, "kind": "فاتورة", "cost": 100.0}]}
                                     ).counts == 0


def test_adjustment_cost_is_matched_like_documents(db):
    AccessDocsImport(db).run({"purchase": [
        {"id": 3, "inv_date": dt.datetime(2026, 1, 7), "party_id": 5, "op_type1": "أجل", "kind": "بيان",
         "lines": [{"id": 3, "item_id": 11, "qty": 10, "unit_price": 50}, {"id": 4, "item_id": 11, "qty": 1,
                                                                          "unit_price": -20}]}]})
    service = AccessStockImport(db)
    data = {"Gard2": [{"id": 1, "item": 11, "qty": -4.0, "kind": "بيان", "cost": 50.0}],
            "3hoda": [{"id": 7, "d": dt.datetime(2026, 4, 6), "item": 10, "qty": -1.0, "kind": None, "cost": 0.0},
                      {"id": 8, "d": None, "item": 10, "qty": -1.0, "kind": None, "cost": 0.0}]}
    report = service.run(data)
    assert db.fetch_value("SELECT s.qty FROM inv.stock_layers s JOIN inv.items i ON i.id = s.item_id "
                          "WHERE i.access_id = 11 AND s.cost = 48") == 6             # 50 بعد الخصم
    assert dict(report.costs) == {"discount": 1, "no_cost": 1}
    assert report.unmatched == ["3hoda:2026-04-06 صنف 10 (100)"] and report.not_imported == ["3hoda 8 (من غير تاريخ)"]
    traces = {(t.ref, t.line): t for t in service.plan(data)[1]}                    # نفس النتيجة بعد النقل
    assert traces["Gard2", 1].access == ("statement", 50, -4) and traces["Gard2", 1].program == ("statement", 48, -4)
    assert traces["3hoda:2026-04-06", 7].access == (None, 0, -1)
    assert traces["3hoda:2026-04-06", 7].program == ("invoice", 100, -1)
    assert traces["3hoda", 8].program[2] == 0
