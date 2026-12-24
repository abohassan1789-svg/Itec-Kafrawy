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
    sell(env, 99, 4, D2, cost=10)
    buy(env, 1, 6, 10, D2)
    post(env, 3, [S(it, wh, -5, unit_cost=10), S(it, wh, 5, "statement", transfer_of=0)], D2, "transfer")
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


def test_all_items_default_and_paging(env):
    populate(env)
    svc = movement_service(env)
    result = svc.report(D1, D5, page_size=None)
    assert result["scope"]["item"] is None and result["item_count"] == 2
    assert result["count"] == 13
    for it in (env["item"], env["item2"]):
        single = svc.report(D1, D5, item_id=it)
        lines = [r for r in result["rows"] if r["item_id"] == it]
        assert lines == single["rows"]
        assert lines[0]["before"] == single["opening"]
        assert lines[-1]["balance"] == single["ending"]
    paged = svc.report(D1, D5, item_id=None, page_size=4, page=4)
    assert paged["rows"] == result["rows"][12:]
    assert paged["rows"][0]["before"] == 0
    no_moves = svc.report(D5, D5, warehouse_id=env["virtual"])
    assert no_moves["count"] == 0
    assert sorted(r["balance"] for r in no_moves["rows"]) == [0, 2]
    assert all(r["idle"] for r in no_moves["rows"])


def test_all_units_separate(env):
    db = env["db"]
    third = db.fetch_value(
        "INSERT INTO inv.items (seq, name, unit_id, tax_code_id, is_service) VALUES "
        "((SELECT max(seq)+1 FROM inv.items),'صنف بالمتر',"
        "(SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1),"
        "(SELECT id FROM acc.tax_codes WHERE code='VAT14'), false) RETURNING id")
    buy(env, 9, 4, 8, D1, it=third)
    buy(env, 10, 7, 10, D1)
    svc = movement_service(env)
    result = svc.report(D1, D5)
    assert sorted(t["ending"] for t in result["totals"]) == [4, 7]
    assert result["item_count"] == 3
    assert result["count"] == 2


def test_permission_and_opening(env):
    svc = movement_service(env)
    it = env["item"]
    post(env, 1, [S(it, env["main"], 7, unit_cost=10)], D1, "opening_stock")
    earlier = svc.report(D1 - dt.timedelta(days=1), D1, item_id=it)
    assert earlier["opening"] == 0 and earlier["rows"][0]["balance"] == 7
    assert svc.report(D1, D1, item_id=it)["opening"] == 7
    for options in (dict(item_id=it, stock_kind="bad"), dict(item_id=-1)):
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
        assert screen.item_edit.currentData() == 0 and screen.result["item_count"] == 2
        assert "item" in screen.shown_keys()
        path_all = tmp_path / "all.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path_all), ""))
        screen.export_excel()
        cells = [str(line[0]) for line in load_workbook(path_all).active.values]
        assert any("كابل نحاس" in c for c in cells) and any("مفتاح" in c for c in cells)
        screen.item_edit.set_value(env["item"])
        assert "item" not in screen.shown_keys()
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
        screen.reset()
        assert screen.item_edit.currentData() == 0 and screen.result["count"] == 13
        screen._page(5)
        screen.review.next_line.click()
        screen.review.next_line.click()
        assert screen.review.detail["name"].text() == "مفتاح"
        screen.review.prev_line.click()
        assert screen.review.detail["name"].text() == "كابل نحاس"
        SESSION.start({"id": 1, "username": "clerk"}, {"rep.item_movement.view"})
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *args: pytest.fail("export denied"))
        screen.export_excel()
    finally:
        screen.close()
        screen.deleteLater()


def test_sec01_cached_movement_step(qapp, env, remote_reader, monkeypatch):
    from app.ui.screens import item_movement_screen as ui

    populate(env)
    service = movement_service(env)
    revoke = remote_reader(service.PERM + ".view")
    screen = ui.ItemMovementScreen(service, today=D5)
    try:
        screen._step(1)
        assert screen.position == 1
        revoke(service.PERM + ".view")
        monkeypatch.setattr(screen.review, "show_line", lambda *a: pytest.fail("revoked movement"))
        screen._step(-1)
        assert not screen.table.rows and screen.result is None
    finally:
        screen.deleteLater()
