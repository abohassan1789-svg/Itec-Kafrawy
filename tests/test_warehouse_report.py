from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.security.session import SESSION
from app.services import warehouse_report_service as service
from app.services.errors import PermissionDenied
from app.ui.common import messages
from app.ui.screen_registry import SCREEN_FACTORIES
from app.ui.screens import warehouse_report_screen as ui
from tests.test_stock_ledger import D1, D2, D3, D4, D5, S, buy, env, post, sell


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def populate(env):
    item, wh, branch = env["item"], env["main"], env["branch"]
    post(env, 1, [S(item, wh, 100, unit_cost=10)], D1, "opening_stock")
    buy(env, 2, 30, 10, D2)
    buy(env, 3, 18, 10, D2, kind="statement")
    sell(env, 4, 25, D3, cost=10)
    post(env, 5, [S(item, wh, 5, unit_cost=10)], D3, "sales_return")
    post(env, 6, [S(item, wh, -3, unit_cost=10)], D3, "purchase_return")
    post(env, 7, [S(item, wh, -10, unit_cost=10), S(item, branch, 10, transfer_of=0)], D4, "transfer")
    post(env, 8, [S(item, wh, -4, unit_cost=10), S(item, env["virtual"], 4, transfer_of=0)], D4, "transfer")
    post(env, 9, [S(item, env["virtual"], -2)], D4, "fake_dispatch")
    post(env, 10, [S(item, wh, 3, unit_cost=10)], D5, "stock_adjustment")
    post(env, 11, [S(item, branch, -1, unit_cost=10)], D5, "stock_adjustment")
    buy(env, 12, "2.125", 15, D3, it=env["item2"])
    return service.WarehouseReportService(env["db"])


def test_totals_and_filters(env):
    svc = populate(env)
    result = svc.report(D1, D5)
    assert result["balanced"] and len(result["rows"]) == 2
    assert result["totals"][0]["ending"] == Decimal("127.125")
    r = svc.report(D2, D5, item_id=env["item"])["rows"][0]
    assert r["opening"] == 100 and r["ending"] == 125
    assert r["transfer_in"] == r["transfer_out"] == 14
    assert r["purchase_invoice"] == 48 and r["sales_invoice"] == 25
    assert r["purchase_return"] == 3 and r["sales_return"] == 5
    assert r["count_in"] == 3 and r["count_out"] == 1 and r["fake_dispatch"] == 2
    assert svc.report(D1, D5, real_only=True, item_id=env["item"])["rows"][0]["ending"] == 123
    assert svc.report(D1, D5, warehouse_id=env["branch"])["rows"][0]["ending"] == 9
    assert svc.report(D1, D5, stock_kind="statement")["rows"][0]["ending"] == 18
    assert svc.report(D5, D5, item_id=env["item"])["rows"][0]["opening"] == 123
    assert svc.report(D1, D1, item_id=env["item"])["rows"][0]["opening"] == 100
    assert svc.report(D1, D5, item_id=env["item"])["rows"][0]["ending"] == env["db"].fetch_value(
        "SELECT sum(qty) FROM inv.stock_balances WHERE item_id=%s", [env["item"]])


def test_movements_and_permissions(env, monkeypatch):
    svc = populate(env)
    monkeypatch.setattr(service, "PAGE_SIZE", 2)
    result = svc.report(D1, D5, warehouse_id=env["main"], stock_kind="invoice", item_id=env["item"])
    lines, more = svc.details(result, env["item"])
    assert more and [r["source_type"] for r in lines] == ["purchase_invoice", "sales_invoice"]
    assert svc.details(result, env["item"], 2)[0][0]["source_type"] == "sales_return"
    SESSION.start({"id": 1, "username": "clerk"}, set())
    with pytest.raises(PermissionDenied):
        svc.report(D1, D5)
    with pytest.raises(PermissionDenied):
        svc.choices()
    with pytest.raises(PermissionDenied):
        svc.details(result, env["item"])


def test_item_lookup_and_excel(qapp, env, tmp_path, monkeypatch):
    svc = populate(env)
    assert "warehouse_report" in SCREEN_FACTORIES
    errors = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: errors.append(str(exc)))
    monkeypatch.setattr(messages, "info", lambda *args: None)
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    from app.ui.screens import stock_report_base

    class TestLookup(stock_report_base.LookupDialog):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.setAttribute(Qt.WA_DontShowOnScreen)

    monkeypatch.setattr(stock_report_base, "LookupDialog", TestLookup)
    screen = ui.WarehouseReportScreen(svc, today=D5)
    try:
        screen.setAttribute(Qt.WA_DontShowOnScreen)
        screen.resize(1340, 760)
        screen.show()
        qapp.processEvents()
        assert not errors and len(screen.result["rows"]) == 2
        assert screen.next_button.isEnabled()
        selected = []

        def choose():
            dlg = qapp.activeModalWidget()
            dlg.search.setText("نحاس")
            selected.append(dlg.table.current_id())
            QTest.keyClick(dlg.search, Qt.Key_Return)
            if dlg.isVisible():
                dlg.reject()

        QTimer.singleShot(0, choose)
        screen.item_find.click()
        assert selected == [env["item"]]
        assert screen.item_edit.currentData() == env["item"]
        assert [r["id"] for r in screen.result["rows"]] == selected
        QTimer.singleShot(0, lambda: qapp.activeModalWidget().reject())
        screen.open_lookup()
        assert screen.item_edit.currentData() == env["item"]
        screen.reset()
        screen.next_button.click()
        assert screen.page == 2
        path = tmp_path / "warehouse.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
        screen.export_excel()
        assert not errors
        sheet = load_workbook(path).active
        assert sheet.max_row == 4 and sheet.max_column == 13
        assert sheet.cell(4, 1).value == "الإجمالي"
        assert sheet.cell(4, 13).value == "127.125"
    finally:
        screen.close()
        screen.deleteLater()


def other_unit_item(db):
    return db.fetch_value(
        "INSERT INTO inv.items (seq, name, unit_id, tax_code_id, is_service) VALUES "
        "((SELECT max(seq)+1 FROM inv.items),'صنف بوحدة مختلفة',"
        "(SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1),"
        "(SELECT id FROM acc.tax_codes WHERE code='VAT14'), false) RETURNING id")


def test_units_and_opening_inside_range(env):
    db = env["db"]
    other_id = other_unit_item(db)
    post(env, 1, [S(env["item"], env["main"], 10, unit_cost=10)], D2, "opening_stock")
    buy(env, 2, 7, 20, D3, it=other_id)
    svc = service.WarehouseReportService(db)
    result = svc.report(D1, D5)
    assert sorted(t["ending"] for t in result["totals"]) == [7, 10]
    assert sum(t["opening_stock"] for t in result["totals"]) == 10
    assert svc.report(D2, D5, item_id=env["item"])["rows"][0]["opening"] == 10
    assert svc.report(D1, D1)["rows"] == []


@pytest.mark.parametrize("action", ["page", "lookup", "filter", "relogin"])
def test_sec01_stock_callbacks(qapp, env, remote_reader, monkeypatch, action):
    from app.services.auth_service import AuthService, DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD
    from app.ui.dialogs.lookup_dialog import LookupDialog

    svc = populate(env)
    revoke = remote_reader(svc.PERM + ".view")
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    screen = ui.WarehouseReportScreen(svc, today=D5)
    calls = []

    def inspect(dialog):
        calls.append(True)
        assert dialog.table.rows
        revoke(svc.PERM + ".view")
        dialog.search.setText("0")
        assert not dialog.table.rows and not dialog.all_rows
        return 0

    try:
        assert screen.result and screen.next_button.isEnabled()
        monkeypatch.setattr(LookupDialog, "exec", inspect)
        if action == "relogin":
            assert AuthService(env["db"]).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
        elif action != "filter":
            revoke(svc.PERM + ".view")
        if action in ("page", "relogin"):
            screen.next_button.click()
        else:
            screen.open_lookup()
        assert bool(calls) == (action == "filter")
        assert screen.result is None and not screen.table.rows
    finally:
        screen.deleteLater()
