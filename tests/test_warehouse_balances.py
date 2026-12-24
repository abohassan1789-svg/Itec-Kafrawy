"""النموذج الثاني · فاتورة وبيان في مخزن واحد."""
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest

from app.repositories.stock_count_repository import StockCountRepository
from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.item_warehouse_balances_service import ItemWarehouseBalancesService
from app.services.warehouse_balances_service import WarehouseBalancesService
from app.ui.common import messages
from app.ui.screen_registry import SCREEN_FACTORIES
from tests.test_stock_ledger import D1, D2, D3, D4, D5, buy, env, item, sell
from tests.test_warehouse_report import populate, qapp


def test_reconcile_across_warehouses_and_year_activity(env):
    summary = populate(env)
    svc = WarehouseBalancesService(env["db"])
    across = ItemWarehouseBalancesService(env["db"])
    for day in (D1, D3, D4, D5):
        for kind in (None, "invoice", "statement"):
            all_rows = across.report(day, stock_kind=kind)["rows"]
            for wh in (env["main"], env["branch"], env["virtual"]):
                result = svc.report(day, warehouse_id=wh, stock_kind=kind)
                assert result["balanced"] and len(result["rows"]) == 2
                ref = summary.report(day.replace(month=1, day=1), day, warehouse_id=wh, stock_kind=kind)
                expected = {r["id"]: r for r in ref["rows"]}
                for row, other in zip(result["rows"], all_rows, strict=True):
                    assert row["id"] == other["id"]
                    for key in ("invoice", "statement", "ending"):
                        assert row[key] == other["parts"].get(wh, {}).get(key, 0)
                    for key in ("opening", "received", "issued", "ending"):
                        assert row[key] == expected.get(row["id"], {}).get(key, 0)
    main = svc.report(D5, warehouse_id=env["main"])
    row = main["rows"][0]
    assert (row["invoice"], row["statement"], row["ending"]) == (96, 18, 114)
    assert row["value"] == 1140
    assert main["totals"][0]["value"] == Decimal("1171.88")


def test_historical_average_by_kind_across_real_warehouses(env):
    svc = WarehouseBalancesService(env["db"])
    buy(env, 1, 10, 15, D1)
    buy(env, 2, 5, 20, D1, kind="statement")
    buy(env, 3, 10, 25, D2, wh=env["branch"])
    buy(env, 4, 10, 50, D2, wh=env["branch"])
    buy(env, 5, 2, 100, D5)
    filters = dict(warehouse_id=env["main"], item_id=env["item"])
    before, = svc.report(D1, **filters)["rows"]
    assert before["invoice_cost"] == 15 and before["value"] == 250
    after, = svc.report(D2, **filters)["rows"]
    assert after["invoice_cost"] == 30 and after["statement_cost"] == 20
    assert after["invoice_value"] == 300 and after["statement_value"] == 100
    assert after["value"] == 400
    statement, = svc.report(D2, stock_kind="statement", **filters)["rows"]
    assert statement["value"] == 100 and "invoice_cost" not in statement
    assert svc.report(D5, **filters)["rows"][0]["invoice_cost"] == Decimal("34.375")


def test_no_cost_data_or_query_for_virtual_or_unauthorized(env, monkeypatch):
    populate(env)
    svc = WarehouseBalancesService(env["db"])
    monkeypatch.setattr(StockCountRepository, "average_costs", lambda *a, **kw: pytest.fail("cost query"))
    for wh in (env["virtual"], env["main"]):
        if wh == env["main"]:
            SESSION.start({"id": 1}, {svc.PERM + ".view", svc.PERM + ".export"})
        res = svc.report(D5, warehouse_id=wh)
        assert not res["show_cost"]
        for row in res["rows"] + res["totals"]:
            assert not any(k.endswith(("cost", "value")) for k in row)
    SESSION.reload_permissions({svc.SHOW_COST, "rep.warehouse_report.view"})
    with pytest.raises(PermissionDenied):
        svc.report(D1, warehouse_id=env["main"])
    with pytest.raises(PermissionDenied):
        svc.choices()


def test_units_negative_idle_and_validation(env):
    db = env["db"]
    uid = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    other = item(db, "صنف بوحدة مختلفة")
    db.execute("UPDATE inv.items SET unit_id=%s WHERE id=%s", [uid, other])
    item(db, "خدمة", service=True)
    buy(env, 1, 1, 15, D1)
    sell(env, 2, 3, D2, allow=True, cost=15)
    buy(env, 3, 4, 12, D1, it=other)
    svc = WarehouseBalancesService(db)
    wh = env["main"]
    res = svc.report(D2, warehouse_id=wh)
    assert sorted(t["ending"] for t in res["totals"]) == [-2, 4]
    assert sorted(t["value"] for t in res["totals"]) == [-30, 48]
    assert len(res["rows"]) == 3 and res["rows"][1]["ending"] == 0
    assert svc.report(D2, warehouse_id=wh, unit_id=uid)["rows"] == [res["rows"][2]]
    assert not svc.report(D2, warehouse_id=wh, unit_id=uid, item_id=env["item"])["rows"]
    for invalid in (dict(warehouse_id=None), dict(warehouse_id=-1), dict(warehouse_id=wh, stock_kind="bad")):
        with pytest.raises(BusinessError):
            svc.report(D2, **invalid)


def test_screen_filters_details_columns_and_excel(remote_reader, qapp, env, monkeypatch, tmp_path):
    from app.ui.screens import stock_report_base, warehouse_balances_screen as ui

    assert "warehouse_balances" in SCREEN_FACTORIES
    populate(env)
    svc = WarehouseBalancesService(env["db"])
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    monkeypatch.setattr(messages, "info", lambda *a: None)
    errors = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, e: errors.append(str(e)))
    path = tmp_path / "balances.xlsx"
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))

    class HiddenLookup(stock_report_base.LookupDialog):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.setAttribute(Qt.WA_DontShowOnScreen)

    def choose():
        dialog = qapp.activeModalWidget()
        dialog.search.setText("نحاس")
        QTest.keyClick(dialog.search, Qt.Key_Return)
        if dialog.isVisible():
            dialog.reject()

    monkeypatch.setattr(stock_report_base, "LookupDialog", HiddenLookup)
    revoke = remote_reader(svc.PERM + ".view", svc.PERM + ".export", svc.SHOW_COST)
    screen = ui.WarehouseBalancesScreen(svc, today=D5)
    try:
        screen.setAttribute(Qt.WA_DontShowOnScreen)
        screen.resize(1300, 720)
        screen.show()
        qapp.processEvents()
        assert not errors and screen.warehouse_combo.currentData() == env["main"]
        assert screen.item_edit.currentData() == 0 and screen.next_button.isEnabled()
        assert screen.cards["value"].text() == "1,171.88"
        assert screen.lookup_shortcut.key().toString() == "F1"
        QTimer.singleShot(0, choose)
        screen.lookup_shortcut.activated.emit()
        assert screen.item_edit.currentData() == env["item"]
        assert screen.cards["value"].text() == "1,140.00"
        QTimer.singleShot(0, lambda: qapp.activeModalWidget().reject())
        screen.item_find.click()
        assert screen.item_edit.currentData() == env["item"]
        screen.stock_combo.setCurrentIndex(2)
        assert screen.shown_keys() == ["name", "unit", "statement", "statement_cost", "statement_value"]
        assert screen.table.rows[0]["statement_value"] == 180
        screen.to_edit.setDate(D1)
        assert screen.table.rows[0]["statement"] == 0
        screen.unit_combo.addItem("وحدة تانية", -1)
        screen.unit_combo.setCurrentIndex(screen.unit_combo.count() - 1)
        assert not screen.export_button.isEnabled() and screen.table.rowCount() == 0
        screen.reset()
        assert screen.item_edit.currentData() == 0 and screen.stock_combo.currentIndex() == 0
        assert screen.result["scope"]["end"] == D5 and screen.unit_combo.currentIndex() == 0
        dialogs = []
        monkeypatch.setattr(ui.QDialog, "exec", lambda dlg: dialogs.append(dlg.findChildren(ui.DataTable)))
        screen.table.cellClicked.emit(0, 0)
        screen.table.cellClicked.emit(1, 0)
        assert len(dialogs) == 1 and dialogs[0][0].columnCount() == 4
        assert dialogs[0][0].rows[-1]["value"] == 1140
        assert dialogs[0][1].rows[0]["ending"] == 114
        screen.next_button.click()
        screen.set_column_visible("invoice_cost", False)
        screen.export_excel()
        sheet = list(load_workbook(path).active.values)
        assert len(sheet) == 4 and sheet[-1][-1] == 1171.88
        assert "متوسط التكلفة فاتورة" not in sheet[0] and "متوسط التكلفة بيان" in sheet[0]
        assert sheet[1][-1] == 1140 and sheet[2][-1] == 31.88
        screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["virtual"]))
        assert screen.shown_keys() == ["name", "unit", "invoice", "statement", "ending"]
        assert screen.cards["value"].parentWidget().isHidden()
        assert all(not screen.column_actions[key].isVisible() for key in ui.COST_KEYS)
        screen.refresh_screen()
        assert screen.warehouse_combo.currentData() == env["virtual"]
        screen.table.cellClicked.emit(0, 0)
        assert dialogs[-1][0].columnCount() == 2
        screen.export_excel()
        assert load_workbook(path).active.max_column == 5
        screen.reset()
        assert screen.warehouse_combo.currentData() == env["main"]
        assert "invoice_cost" not in screen.shown_keys() and "statement_cost" in screen.shown_keys()
        screen.reset_columns()
        revoke(svc.SHOW_COST)
        screen.export_excel()
        assert load_workbook(path).active.max_column == 5
        screen.run()
        assert not screen.result["show_cost"] and screen.cards["value"].text() == "—"
        revoke(svc.PERM + ".export")
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("تصدير من غير صلاحية"))
        screen.export_excel()
        assert not errors
    finally:
        screen.close()
        screen.deleteLater()


def test_repeating_keeps_custom_plans(env):
    from tests.helpers import check_custom_plans

    populate(env)
    svc = WarehouseBalancesService(env["db"])
    check_custom_plans(env["db"], lambda: svc.report(D5, warehouse_id=env["main"]))
