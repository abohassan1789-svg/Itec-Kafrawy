"""حركة التحويلات · مستند واحد وحركتان لكل صنف في الدفتر."""
import pytest
from openpyxl import load_workbook
from PySide6.QtCore import Qt

from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.item_movement_service import ItemMovementService
from app.services.warehouse_report_service import WarehouseReportService
from tests.test_stock_transfers import D1, D2, D3, buy, data, env, qapp


def sample(e):
    from app.services.stock_transfer_report_service import StockTransferReportService

    db, s, a, b = e["db"], e["service"], e["item"], e["item2"]
    unit = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    db.execute("UPDATE inv.items SET unit_id=%s WHERE id=%s", [unit, b])
    db.execute("INSERT INTO inv.item_units(item_id,unit_id,factor) VALUES (%s,%s,12)", [a, unit])
    buy(e, 1, 100, 5)
    buy(e, 2, 20, 4, it=b)
    for doc in (data(e, [(a, 2, unit), (b, "3.125")], note="طلب الفرع"),
                data(e, [(a, 5)], to=e["main"], tk="statement"),
                data(e, [(a, 7)], to=e["virtual"], d=D3)):
        s.post(s.save_draft(None, doc))
    e["draft"] = s.save_draft(None, data(e, [(a, 10)]))
    return StockTransferReportService(db)


def test_paging_routes_and_ledger(env):
    svc = sample(env)
    res = svc.report(D1, D3, page_size=1, page=3)
    assert (res["count"], res["documents"], res["items"], res["pages"]) == (4, 3, 2, 4)
    assert res["routes"] == dict(wh=1, kind=1, virtual=1)
    assert res["rows"][0]["base_qty"] == 24
    assert sorted(t["base_qty"] for t in res["totals"]) == [3.125, 36]
    assert svc.report(D2, D2, route="kind")["rows"][0]["to_kind"] == "بيان"
    assert svc.report(D1, D3, route="virtual")["rows"][0]["base_qty"] == 7
    assert svc.report(D1, D1)["count"] == 0
    for wh in (env["main"], env["branch"], env["virtual"]):
        for it in (env["item"], env["item2"]):
            filters = dict(warehouse_id=wh, item_id=it)
            summary = WarehouseReportService(env["db"]).report(D1, D3, **filters)["rows"]
            card = ItemMovementService(env["db"]).report(D1, D3, **filters)["rows"]
            for side, key, amount in (("source", "transfer_out", "issued"), ("target", "transfer_in", "received")):
                part = svc.report(D1, D3, item_id=it, **{side: wh})
                total = sum(t["base_qty"] for t in part["totals"])
                assert total == sum(r[key] for r in summary)
                assert total == sum(r[amount] for r in card if r.get("source_type") == "transfer")


def test_full_document_and_permissions(env):
    svc = sample(env)
    res = svc.report(D1, D3, route="wh", item_id=env["item2"])
    assert res["count"] == res["items"] == 1
    tid = res["rows"][0]["id"]
    doc = svc.document(tid)
    assert len(doc["lines"]) == 2 and doc["description"] == "طلب الفرع"
    assert [doc["lines"][0][k] for k in ("qty", "factor", "base_qty")] == [2, 12, 24]
    for bad in (env["draft"], -1):
        with pytest.raises(BusinessError):
            svc.document(bad)
    with pytest.raises(BusinessError):
        svc.report(D1, D3, route="bad")
    env["service"].unpost(tid)
    assert svc.report(D1, D3, route="wh")["count"] == 0
    SESSION.start({"id": 1, "username": "other"}, {"rep.warehouse_report.view"})
    for call in (svc.choices, lambda: svc.report(D1, D3), lambda: svc.document(tid)):
        with pytest.raises(PermissionDenied):
            call()


def test_screen(qapp, env, tmp_path, monkeypatch):
    from app.ui.screens import stock_transfer_report_screen as ui
    from app.ui.screen_registry import SCREEN_FACTORIES

    assert "stock_transfer_report" in SCREEN_FACTORIES
    svc = sample(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    screen = ui.StockTransferReportScreen(svc, today=D3)
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.resize(1300, 730)
    screen.show()
    qapp.processEvents()
    try:
        assert screen.item_edit.currentData() == 0 and screen.cards["documents"].text() == "3"
        screen.next_button.click()
        assert screen.page == 2
        screen.set_column_visible("to_kind", False)
        path = tmp_path / "all.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        screen.export_excel()
        values = list(load_workbook(path).active.values)
        assert len(values) == 7 and len(values[0]) == len(screen.COLUMNS) - 1
        assert [r[-1] for r in values[1:5]] == [7, 5, 24, 3.125]
        screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["branch"]))
        assert screen.result["count"] == 0
        screen.swap.click()
        assert screen.result["count"] == 2
        screen.item_edit.set_value(env["item2"])
        assert screen.result["count"] == 1
        seen = []
        monkeypatch.setattr(ui.QDialog, "exec", lambda d: seen.append(d.findChild(ui.DataTable).rows))
        screen.table.cellClicked.emit(0, 1)
        assert len([r for r in seen[0] if not r.get("total")]) == 2
        screen.reset()
        assert screen.result["count"] == 4
        SESSION.start({"id": 1, "username": "reader"}, {"rep.stock_transfer_report.view"})
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("export"))
        screen.export_excel()
    finally:
        screen.close()
        screen.deleteLater()

def test_compact_filters_and_preferences(qapp, env, monkeypatch):
    from app.ui.screens.stock_transfer_report_screen import StockTransferReportScreen
    from app.ui.dialogs.lookup_dialog import LookupDialog

    service = sample(env)
    first = StockTransferReportScreen(service, today=D3)
    first.set_column_visible("from_kind", False)
    first.deleteLater()
    screen = StockTransferReportScreen(service, today=D3)
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.resize(1000, 600)
    screen.show()
    qapp.processEvents()
    try:
        assert "from_kind" not in screen.shown_keys()
        calls = []
        monkeypatch.setattr(LookupDialog, "exec", lambda d: calls.append(d.table.rowCount()))
        screen.lookup_shortcut.activated.emit()
        screen.item_find.click()
        assert calls == [3, 3]
        assert screen.item_edit.width() >= 220
    finally:
        screen.close()
        screen.deleteLater()
