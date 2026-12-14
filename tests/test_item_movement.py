"""المرحلة 12 · كارت الصنف ومراجعة المستند."""
import datetime as dt

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QDate, Qt

from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.ui.common import messages
from app.ui.screen_registry import SCREEN_FACTORIES
from tests.test_stock_ledger import D1, D2, D3, D4, D5, S, buy, env, post, sell
from tests.test_warehouse_report import populate, qapp


def movement_service(env):
    from app.services.item_movement_service import ItemMovementService

    return ItemMovementService(env["db"])


def test_running_balance_matches_summary(env):
    summary = populate(env)
    service = movement_service(env)
    for wh in (None, env["main"], env["branch"], env["virtual"], "real"):
        for kind in (None, "invoice", "statement"):
            filters = dict(item_id=env["item"], warehouse_id=None if wh == "real" else wh,
                           real_only=wh == "real", stock_kind=kind)
            result = service.report(D1, D5, **filters)
            ref = summary.report(D1, D5, **filters)["rows"]
            for key in ("opening", "received", "issued", "ending"):
                assert result[key] == (ref[0][key] if ref else 0)
            balance = result["opening"]
            for r in result["rows"]:
                assert r["before"] == balance
                balance += r["received"] - r["issued"]
                assert r["balance"] == balance
                assert r["source_type"] != "opening_stock"
            assert balance == result["ending"]
    result = service.report(D4, D4, item_id=env["item"], warehouse_id=env["main"])
    assert result["rows"][0]["other_warehouse"] == "مخزن الفرع"
    assert result["rows"][0]["issued"] == 10
    received = service.report(D4, D4, item_id=env["item"], warehouse_id=env["branch"])
    assert received["rows"][0]["other_id"] == env["main"]
    assert received["ending"] == 10


def test_order_paging_and_no_movements(env):
    svc = movement_service(env)
    it, wh = env["item"], env["main"]
    buy(env, 51, 12, 10, D1)
    sell(env, 99, 4, D2)
    buy(env, 1, 6, 10, D2)
    post(env, 3, [S(it, wh, -5), S(it, wh, 5, "statement", transfer_of=0)], D2, "transfer")
    both = svc.report(D2, D2, item_id=it)
    assert [r["balance"] for r in both["rows"]] == [8, 14, 9, 14]
    assert both["rows"][-1]["other_kind"] == "فاتورة"
    second = svc.report(D2, D2, item_id=it, page=2, page_size=2)
    assert second["count"] == 4 and second["page"] == 2
    assert second["rows"] == both["rows"][2:]
    assert second["rows"][0]["before"] == 14
    assert second["opening"] == 12 and second["ending"] == 14
    quiet = svc.report(D3, D5, item_id=it)
    assert quiet["count"] == 0 and quiet["rows"] == []
    assert quiet["opening"] == quiet["ending"] == 14
    assert svc.report(D1, D5, item_id=env["item2"])["ending"] == 0
    assert svc.report(D2, D1, item_id=it)["ending"] == 14


def test_permission_and_opening(env):
    svc = movement_service(env)
    it = env["item"]
    post(env, 1, [S(it, env["main"], 7, unit_cost=10)], D1, "opening_stock")
    earlier = svc.report(D1 - dt.timedelta(days=1), D1, item_id=it)
    assert earlier["opening"] == 0 and earlier["rows"][0]["balance"] == 7
    assert svc.report(D1, D1, item_id=it)["opening"] == 7
    for options in (dict(item_id=None), dict(item_id=it, stock_kind="bad"), dict(item_id=-1)):
        with pytest.raises(BusinessError):
            svc.report(D1, D5, **options)
    SESSION.start({"id": 1, "username": "clerk"}, {"rep.warehouse_report.view"})
    with pytest.raises(PermissionDenied):
        svc.report(D1, D5, item_id=it)
    with pytest.raises(PermissionDenied):
        svc.choices()


def test_screen_and_export(qapp, env, monkeypatch, tmp_path):
    assert "item_movement" in SCREEN_FACTORIES
    from app.ui.screens import item_movement_screen as ui

    populate(env)
    service = movement_service(env)
    errors = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: errors.append(str(exc)))
    monkeypatch.setattr(messages, "info", lambda *a: None)
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    screen = ui.ItemMovementScreen(service, today=D5)
    try:
        screen.setAttribute(Qt.WA_DontShowOnScreen)
        screen.resize(1350, 780)
        screen.show()
        qapp.processEvents()
        screen.item_edit.set_value(env["item"])
        assert not errors and screen.result["count"] > 2
        assert screen.review.detail["balance"].text() == "130"
        dialogs = []

        def inspect_dialog(dlg):
            dialogs.append(dlg.windowTitle())
            assert screen.position == 1

        monkeypatch.setattr(ui.QDialog, "exec", inspect_dialog)
        screen.table.select_index(2)
        screen.table.cellClicked.emit(2, screen.column_keys().index("source_no"))
        assert dialogs and "مراجعة" in dialogs[0]
        screen.review.prev_line.click()
        screen.set_column_visible("movement_date", False)
        screen.review.next_line.click()
        assert screen.position == 1
        screen.review.next_line.click()
        assert screen.page == 2 and screen.position == 0
        assert screen.result["rows"][0]["before"] == 148
        assert screen.review.detail["balance"].text() == "123"
        screen.review.prev_line.click()
        assert screen.page == 1 and screen.position == 1
        screen.reset_columns()
        path = tmp_path / "card.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
        screen.export_excel()
        assert not errors
        sheet = load_workbook(path).active
        assert sheet.max_row == screen.result["count"] + 3
        assert str(sheet.cell(sheet.max_row, sheet.max_column).value) == "125"
        screen.item_edit.set_value(env["item2"])
        assert screen.result["count"] == 1 and not screen.review.next_line.isEnabled()
        screen.from_edit.setDate(QDate(D4.year, D4.month, D4.day))
        assert not screen.result["count"] and not screen.review.prev_line.isEnabled()
        assert screen.review.detail["balance"].text() == "—"
        SESSION.start({"id": 1, "username": "clerk"}, {"rep.item_movement.view"})
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *args: pytest.fail("export denied"))
        screen.export_excel()
    finally:
        screen.close()
        screen.deleteLater()
