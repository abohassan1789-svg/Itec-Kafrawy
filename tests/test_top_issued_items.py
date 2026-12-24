"""أعلى الأصناف صرفاً · ترتيب مستقل لكل وحدة ومراجعة سطور دفتر المخزون."""
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QDate, Qt

from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.warehouse_report_service import WarehouseReportService
from tests.test_fake_dispatches import D0, D1, D2, D3, data, env, item, line, qapp, to_virtual
from tests.test_stock_ledger import S, buy, post, sell


def service(e):
    from app.services.top_issued_items_service import TopIssuedItemsService
    return TopIssuedItemsService(e["db"])


def example(e):
    to_virtual(e)
    doc = e["service"].save_draft(None, data(e, [line(e, qty="3.125")]), post=True)
    e["service"].save_draft(None, data(e, [line(e, qty=2)]))
    buy(e, 50, 40, 15, D1)
    sell(e, 50, 7, D1, cost=15)
    sell(e, 51, 5, D2, cost=15)
    buy(e, 52, 9, 15, D1, kind="statement")
    sell(e, 52, 4, D2, kind="statement", cost=15)
    post(e, 1, [S(e["item"], e["main"], 2, unit_cost=15)], D2, "sales_return")
    post(e, 2, [S(e["item"], e["main"], -1, unit_cost=15)], D2, "stock_adjustment")
    post(e, 3, [S(e["item"], e["main"], -2, unit_cost=15)], D2, "purchase_return")
    sell(e, 53, 3, D3, cost=15)
    return doc


def ranked_sample(e):
    db = e["db"]
    uid = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    ids = [e["item"], e["item2"]] + [item(db, f"منتج {n}") for n in range(16)]
    for n, it in enumerate(ids):
        if n >= 12:
            db.execute("UPDATE inv.items SET unit_id=%s WHERE id=%s", [uid, it])
        amount = max(2, 12-n) if n < 12 else n
        buy(e, 20+n, 40, 3, D1, it=it)
        sell(e, 20+n, amount, D2, it=it, cost=3)
    return uid


def test_posted_only_scope_and_details(env):
    svc = service(env)
    doc = example(env)
    r = svc.report(D0, D2)
    row, = r["rows"]
    assert row["sale"] == 16 and row["issue"] == Decimal("3.125")
    assert row["quantity"] == Decimal("19.125") and row["share"] == 1
    assert row["rank"] == r["count"] == 1
    ref, = WarehouseReportService(env["db"]).report(D0, D2)["rows"]
    assert row["quantity"] == ref["sales_invoice"] + ref["fake_dispatch"] < ref["issued"]
    assert svc.report(D1, D1, warehouse_id=env["main"])["rows"][0]["quantity"] == 7
    assert svc.report(D0, D0)["rows"] == []
    assert svc.report(D2, D2, stock_kind="statement")["rows"][0]["quantity"] == 4
    assert svc.report(D1, D2, source="sales_invoice")["rows"][0]["quantity"] == 16
    assert not svc.report(D1, D2, warehouse_id=env["virtual"], source="sales_invoice")["rows"]
    assert svc.report(D1, D2, item_id=env["item2"])["count"] == 0
    a = svc.details(r, env["item"], page_size=2)
    b = svc.details(r, env["item"], page_size=2, page=2)
    assert a["total"] == b["total"] == row["quantity"]
    assert a["pages"] == 2 and sum(x["quantity"] for x in a["rows"] + b["rows"]) == row["quantity"]
    assert all(x["movement_date"] == D2 for x in a["rows"])
    fake = svc.report(D0, D2, source="fake_dispatch")
    record, = svc.details(fake, env["item"])["rows"]
    assert record["quantity"] == Decimal("3.125") and record["source_no"].startswith("FD-")
    env["service"].unpost(doc)
    assert not svc.report(D0, D2, source="fake_dispatch")["rows"]


def test_top_per_unit_and_full_denominators(env):
    svc = service(env)
    uid = ranked_sample(env)
    full = svc.report(D1, D3, limit=None)
    assert len(full["rows"]) == full["count"] == 18
    assert len(svc.report(D1, D3)["rows"]) == 16
    short = svc.report(D1, D3, limit=5)
    assert len(short["rows"]) == 10 and short["count"] == 18
    assert len(svc.report(D1, D2, unit_id=uid)["rows"]) == 6
    for group in short["groups"]:
        rows = [r for r in full["rows"] if r["unit_id"] == group["unit_id"]]
        assert rows == sorted(rows, key=lambda r: (-r["quantity"], r["code"]))
        assert group["rows"] == rows[:5]
        assert group["quantity"] == sum(r["quantity"] for r in rows)
        assert group["shown"]["quantity"] == sum(r["quantity"] for r in rows[:5])
        assert group["shown"]["share"] == group["shown"]["quantity"] / group["quantity"]
        assert group["shown"]["share"] < 1
        assert rows[0]["share"] == rows[0]["quantity"] / group["quantity"]
        assert [r["rank"] for r in rows[:5]] == [1, 2, 3, 4, 5]


def test_invalid_filters_and_permissions(env):
    svc = service(env)
    for filters in [dict(limit=3), dict(source="transfer"), dict(stock_kind="unknown")]:
        with pytest.raises(BusinessError):
            svc.report(D1, D3, **filters)
    with pytest.raises(BusinessError):
        svc.report(D3, D1)
    result = svc.report(D1, D3)
    SESSION.start({"id": 1}, {svc.PERM + ".export", "rep.warehouse_report.view"})
    for call in (svc.choices, lambda: svc.report(D1, D3), lambda: svc.details(result, env["item"])):
        with pytest.raises(PermissionDenied):
            call()


def test_ui_groups_filter_lookup_paging_and_excel(env, qapp, monkeypatch, tmp_path):
    from app.ui.screens import top_issued_items_screen as ui
    from app.ui.screen_registry import SCREEN_FACTORIES
    from app.ui.dialogs.lookup_dialog import LookupDialog

    assert "top_issued_items" in SCREEN_FACTORIES
    ranked_sample(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 4)
    svc = service(env)
    s = ui.TopIssuedItemsScreen(svc, today=D3)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    s.resize(1280, 735)
    s.show()
    qapp.processEvents()
    try:
        assert s.cards["count"].text() == "18" and s.limit_combo.currentData() == 10
        assert s.item_edit.currentData() == 0
        seen = []
        monkeypatch.setattr(LookupDialog, "exec", lambda d: seen.append(d.table.rowCount()))
        s.lookup_shortcut.activated.emit()
        s.item_find.click()
        assert seen == [19, 19]
        s.limit_combo.setCurrentIndex(s.limit_combo.findData(5))
        s.next_button.click()
        assert s.page == 2 and s.cards["count"].text() == "18"
        assert len([r for r in s.table.rows if r.get("group")]) == 2
        s.set_column_visible("issue", False)
        idx = next(i for i,r in enumerate(s.table.rows) if "item_id" in r)
        monkeypatch.setattr(ui.QDialog, "exec", lambda d: seen.append(d.findChild(ui.DataTable).rows))
        s.table.cellClicked.emit(idx, 1)
        assert seen[-1][0]["quantity"] == s.table.rows[idx]["quantity"]
        path = tmp_path / "rank.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_excel()
        wb = load_workbook(path)
        rows = list(wb.active.values)
        assert "صرف وهمي" not in rows[0] and "الوحدة" in rows[0]
        assert len([r for r in rows if isinstance(r[0], int)]) == 10
        assert len(wb.sheetnames) == 2
        assert 0 < rows[1][-1] < 1
        s.source_combo.setCurrentIndex(s.source_combo.findData("fake_dispatch"))
        assert not s.table.rows and not s.export_button.isEnabled()
        s.reset()
        assert s.limit_combo.currentData() == 10 and s.result["count"] == 18
        s._set_period("year")
        assert s.from_edit.date() == QDate(2026, 1, 1)
        s.from_edit.setDate(QDate(2026, 4, 1))
        assert s.result is None and not s.table.rows
        s.reset()
        SESSION.start({"id": 1}, {svc.PERM + ".view"})
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("export"))
        s.export_excel()
        SESSION.reload_permissions(set())
        s.run()
        assert s.result is None and not s.table.rows
    finally:
        s.close()
        s.deleteLater()

def test_real_sale_in_secondary_unit_and_unpost(env):
    from tests.test_sales_invoices import data as sales_data

    svc = service(env)
    db = env["db"]
    other = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    db.execute("INSERT INTO inv.item_units (item_id, unit_id, factor) VALUES (%s,%s,12)", [env["item"], other])
    buy(env, 9, 30, 5, D1)
    sid = env["sales"].save_draft(None, sales_data(env, [line(env, qty=2, price=1800, layer_cost=5, unit_id=other)], d=D2))
    assert svc.report(D1, D3)["rows"] == []
    env["sales"].post(sid)
    r = svc.report(D1, D3)
    assert r["rows"][0]["quantity"] == 24
    assert r["rows"][0]["unit_id"] != other
    assert svc.details(r, env["item"])["rows"][0]["source_no"] == env["sales"].get_invoice(sid)["invoice_no"]
    env["sales"].unpost(sid)
    assert not svc.report(D1, D3)["rows"]


def test_rtl_percent_and_saved_columns(env, qapp):
    from app.ui.screens.top_issued_items_screen import TopIssuedItemsScreen

    svc = service(env)
    buy(env, 1, 30, 5, D1)
    sell(env, 2, 12, D1, cost=5)
    a = TopIssuedItemsScreen(svc, today=D3)
    a.set_column_visible("issue", False)
    a.deleteLater()
    b = TopIssuedItemsScreen(svc, today=D3)
    try:
        assert "issue" not in b.shown_keys() and b.table.isColumnHidden(3)
        cell = b.table.item(1, 5)
        assert "100.0%" in cell.text()
        assert cell.textAlignment() & Qt.AlignAbsolute.value
    finally:
        b.deleteLater()


def test_sec01_ranked_detail(env, qapp, remote_reader):
    from app.ui.screens.top_issued_items_screen import TopIssuedItemsScreen

    ranked_sample(env)
    svc = service(env)
    revoke = remote_reader(svc.PERM + ".view")
    screen = TopIssuedItemsScreen(svc, today=D3)
    try:
        assert screen.table.rows
        revoke(svc.PERM + ".view")
        screen._details(0, 1)
        assert screen.result is None and not screen.table.rows
    finally:
        screen.deleteLater()
