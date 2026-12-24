"""أرصدة الأصناف في كل المخازن · المرحلة ١٢."""
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest

from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.item_movement_service import ItemMovementService
from app.services.item_warehouse_balances_service import ItemWarehouseBalancesService
from app.ui.common import messages
from app.ui.screen_registry import SCREEN_FACTORIES
from tests.test_stock_ledger import D1, D2, D3, D4, D5, S, buy, env, item, post, sell
from tests.test_warehouse_report import populate, qapp


def test_matches_both_reports_by_date_kind_and_warehouse(env):
    summary = populate(env)
    movement = ItemMovementService(env["db"])
    svc = ItemWarehouseBalancesService(env["db"])
    for date in (D1, D3, D4, D5):
        for kind in (None, "invoice", "statement"):
            res = svc.report(date, stock_kind=kind)
            assert res["balanced"] and len(res["rows"]) == 2
            for row in res["rows"]:
                args = dict(stock_kind=kind, item_id=row["id"])
                assert row["ending"] == movement.report(D1, date, **args)["ending"]
                details = svc.details(res, row)
                assert details[-1]["ending"] == row["invoice"] + row["statement"] == row["ending"]
                for w, part in zip(res["warehouses"], details[:-1], strict=True):
                    ref = summary.report(D1, date, warehouse_id=w["id"], **args)["rows"]
                    assert part["ending"] == (ref[0]["ending"] if ref else 0)
    res = svc.report(D5, item_id=env["item"])
    row, = res["rows"]
    assert (row["real"], row["virtual"], row["ending"]) == (123, 2, 125)
    assert (row["invoice"], row["statement"]) == (107, 18)
    assert row["percent"] == Decimal("91.2")
    assert row["largest"] == next(w["name"] for w in res["warehouses"] if w["id"] == env["main"])
    assert svc.report(D5)["totals"][0]["ending"] == Decimal("127.125")


def test_units_zero_and_service_items(env):
    db = env["db"]
    unit = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    other = item(db, "صنف بوحدة تانية")
    db.execute("UPDATE inv.items SET unit_id=%s WHERE id=%s", [unit, other])
    item(db, "خدمة", service=True)
    buy(env, 1, 5, 10, D1)
    buy(env, 2, "3.123456", 11, D1, it=other)
    svc = ItemWarehouseBalancesService(db)
    items, units = svc.choices()
    assert len(items) == 3 and len(units) == 2
    res = svc.report(D5)
    assert sorted(t["ending"] for t in res["totals"]) == [Decimal("3.123456"), 5]
    idle = next(r for r in res["rows"] if r["id"] == env["item2"])
    assert idle["ending"] == 0 and idle["largest"] is idle["percent"] is None
    assert all(r["ending"] == 0 for r in svc.details(res, idle))
    assert svc.report(D5, unit_id=unit)["rows"] == [next(r for r in res["rows"] if r["id"] == other)]
    assert not svc.report(D5, unit_id=unit, item_id=env["item"])["rows"]


def test_negative_and_offsetting_stock(env):
    svc = ItemWarehouseBalancesService(env["db"])
    buy(env, 1, 5, 10, D1)
    sell(env, 2, 2, D2, wh=env["branch"], allow=True)
    sell(env, 3, 3, D3, wh=env["branch"], allow=True)
    sell(env, 4, 1, D4, wh=env["branch"], allow=True)
    for date, expected in ((D2, 3), (D3, 0), (D4, -1)):
        row, = svc.report(date, item_id=env["item"])["rows"]
        assert row["ending"] == expected and row["negative"] and row["percent"] is None
        assert row["parts"][env["branch"]]["ending"] == expected - 5


def test_dynamic_warehouses_and_snapshot(env):
    db = env["db"]
    svc = ItemWarehouseBalancesService(db)
    old = svc.report(D5, item_id=env["item"])
    extra = db.fetch_value("INSERT INTO inv.warehouses (seq,name_ar) VALUES "
                           "((SELECT max(seq)+1 FROM inv.warehouses),'مخزن جديد') RETURNING id")
    buy(env, 1, 8, 12, D1, wh=extra)
    post(env, 2, [S(env["item"], extra, -3, unit_cost=12),
                  S(env["item"], extra, 3, "statement", transfer_of=0)], D2, "transfer")
    res = svc.report(D5, item_id=env["item"])
    row, = res["rows"]
    assert row["largest"] == "مخزن جديد" and row["percent"] == 100
    assert row["parts"][extra] == dict(invoice=5, statement=3, ending=8)
    assert len(res["warehouses"]) == len(old["warehouses"]) + 1
    assert svc.details(old, old["rows"][0])[-1]["ending"] == 0


def test_multiple_virtual_warehouses_and_ties(env):
    extra = env["db"].fetch_value("INSERT INTO inv.warehouses (seq,name_ar,is_virtual) VALUES "
                                  "((SELECT max(seq)+1 FROM inv.warehouses),'وهمي إضافي',true) RETURNING id")
    buy(env, 1, 14, 10, D1)
    for doc, dest in enumerate((env["virtual"], extra), 2):
        post(env, doc, [S(env["item"], env["main"], -6, unit_cost=10),
                        S(env["item"], dest, 6, transfer_of=0)], D2, "transfer")
    svc = ItemWarehouseBalancesService(env["db"])
    res = svc.report(D2, item_id=env["item"])
    row, = res["rows"]
    assert row["virtual"] == 12 and row["real"] == 2
    assert row["largest"] == next(w["name"] for w in res["warehouses"] if w["id"] == env["virtual"])
    assert sum(part["ending"] for part in svc.details(res, row)[:-1]) == 14


def test_permissions_and_validation(env):
    svc = ItemWarehouseBalancesService(env["db"])
    with pytest.raises(BusinessError):
        svc.report(D5, stock_kind="other")
    res = svc.report(D5)
    SESSION.start({"id": 1, "username": "clerk"}, {"rep.item_movement.view", "rep.warehouse_report.view"})
    with pytest.raises(PermissionDenied):
        svc.choices()
    with pytest.raises(PermissionDenied):
        svc.report(D5)
    with pytest.raises(PermissionDenied):
        svc.details(res, res["rows"][0])


def test_screen_lookup_details_and_excel(qapp, env, tmp_path, monkeypatch):
    from app.ui.screens import item_warehouse_balances_screen as ui, stock_report_base

    assert "item_warehouse_balances" in SCREEN_FACTORIES
    populate(env)
    errors = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: errors.append(str(exc)))
    monkeypatch.setattr(messages, "info", lambda *args: None)
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)

    class HiddenLookup(stock_report_base.LookupDialog):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.setAttribute(Qt.WA_DontShowOnScreen)

    monkeypatch.setattr(stock_report_base, "LookupDialog", HiddenLookup)
    screen = ui.ItemWarehouseBalancesScreen(ItemWarehouseBalancesService(env["db"]), today=D5)
    try:
        screen.setAttribute(Qt.WA_DontShowOnScreen)
        screen.resize(1250, 700)
        screen.show()
        qapp.processEvents()
        assert not errors and screen.item_edit.currentData() == 0
        assert screen.cards["count"].text() == "2" and screen.next_button.isEnabled()
        assert screen.table.rows[-1]["ending"] == Decimal("127.125")
        index = screen.table.model().index(0, 2)
        area = screen.bars.track(screen.table.visualRect(index))
        segments = list(screen.bars.segments(area, screen.table.rows[0]))
        assert sum(s.width() for s, *_ in segments) == area.width()
        assert [a for _, _, _, a in segments] == [114, 9, 2]

        def choose():
            dlg = qapp.activeModalWidget()
            dlg.search.setText("نحاس")
            QTest.keyClick(dlg.search, Qt.Key_Return)
            if dlg.isVisible():
                dlg.reject()

        assert screen.lookup_shortcut.key().toString() == "F1"
        QTimer.singleShot(0, choose)
        screen.lookup_shortcut.activated.emit()
        assert screen.item_edit.currentData() == env["item"]
        QTimer.singleShot(0, lambda: qapp.activeModalWidget().reject())
        screen.item_find.click()
        assert screen.item_edit.currentData() == env["item"]
        dialogs = []
        monkeypatch.setattr(ui.QDialog, "exec", lambda dlg: dialogs.append(dlg.findChild(ui.DataTable).rows))
        screen.table.cellClicked.emit(0, 0)
        screen.table.cellClicked.emit(1, 0)
        assert len(dialogs) == 1 and dialogs[0][-1]["ending"] == 125
        assert dialogs[0][-1]["statement"] == 18
        screen.stock_combo.setCurrentIndex(screen.stock_combo.findData("statement"))
        screen.to_edit.setDate(D1)
        assert screen.table.rows[0]["ending"] == 0
        screen.unit_combo.addItem("وحدة مختلفة", -1)
        screen.unit_combo.setCurrentIndex(screen.unit_combo.count() - 1)
        assert not screen.export_button.isEnabled() and screen.table.rowCount() == 0
        assert "وحدة الصنف" in screen.count_label.text()
        screen.reset()
        assert screen.item_edit.currentData() == 0 and screen.result["scope"]["end"] == D5
        assert screen.unit_combo.currentIndex() == screen.stock_combo.currentIndex() == 0
        screen.next_button.click()
        assert screen.page == 2
        path = tmp_path / "balances.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        screen.set_column_visible("percent", False)
        screen.export_excel()
        sheet = list(load_workbook(path).active.values)
        assert len(sheet) == 4 and sheet[-1][-1] == 127.125
        assert "نسبته" not in sheet[0] and "مخزن الفرع" in sheet[0]
        assert sheet[-1][sheet[0].index("مخزن الفرع")] == 9
        screen.set_column_visible("distribution", False)
        screen.export_excel()
        assert "مخزن الفرع" not in next(load_workbook(path).active.values)
        screen.reset_columns()
        assert not errors
        SESSION.start({"id": 1, "username": "clerk"}, {"rep.item_warehouse_balances.view"})
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("تصدير من غير صلاحية"))
        screen.export_excel()
    finally:
        screen.close()
        screen.deleteLater()
