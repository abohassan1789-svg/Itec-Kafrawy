"""تقييم المخزون في تاريخ ومطابقته بالقيود المرحّلة."""
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QDate, Qt

from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.warehouse_balances_service import WarehouseBalancesService
from tests.test_cost_differences import D0, D1, D2, D3, book_all, buy, env, qapp, sell
from tests.test_stock_transfers import buy as receive, data
from app.services.stock_transfer_service import StockTransferService


def service(env):
    from app.services.stock_valuation_service import StockValuationService
    return StockValuationService(env["db"])


def sample(e):
    buy(e, 10, 100, D0)
    buy(e, 4, "21.25", D0, it=e["item2"])
    transfers = StockTransferService(e["db"])
    for dest, kind, n in (("branch", "invoice", 4), ("main", "statement", 2), ("virtual", "invoice", 1)):
        transfers.post(transfers.save_draft(None, data(e, [(e["item"], n)], to=e[dest], tk=kind, d=D1)))


def test_valuation_reconciles_as_of_requested_day(env):
    svc = service(env)
    buy(env, 10, 100, D0)
    sell(env, 5, D2)
    buy(env, 10, 160, D1)
    book_all(env, D3)
    for day, expected in [(D0, (1000, 1000, 0)), (D1, (2600, 2600, 0)),
                          (D2, (1950, 2100, -150)), (D3, (1950, 1950, 0))]:
        r = svc.report(day)
        assert (r["value"], r["accounts"], r["gap"]) == expected
        assert r["rows"][0]["cost"] == (100 if day == D0 else 130)
    assert env["service"].summary()["accounts"] == r["accounts"]


def test_real_warehouses_kinds_and_partial_scope(env):
    svc = service(env)
    sample(env)
    r = svc.report(D2)
    assert (r["count"], len(r["rows"])) == (2, 4)
    assert (r["invoice"], r["statement"], r["value"], r["accounts"], r["gap"]) == (785, 200, 985, 985, 0)
    assert {w["id"] for w in svc.choices()[1]} == {env["main"], env["branch"]}
    for w in r["warehouses"]:
        result = WarehouseBalancesService(env["db"]).report(D2, warehouse_id=w["warehouse_id"])
        for kind in ("invoice", "statement"):
            assert w[kind] == sum(x[kind + "_value"] for x in result["rows"])
        assert w["value"] == w["invoice"] + w["statement"]
    for filters, value in [(dict(stock_kind="statement"), 200), (dict(warehouse_id=env["branch"]), 400),
                           (dict(item_id=env["item"]), 900), (dict(unit_id=r["rows"][0]["unit_id"]), 985)]:
        part = svc.report(D2, **filters)
        assert part["accounts"] is part["gap"] is None and part["value"] == value
    for invalid in (dict(stock_kind="unknown"), dict(warehouse_id=env["virtual"]), dict(warehouse_id=-1)):
        with pytest.raises(BusinessError):
            svc.report(D2, **invalid)


def test_average_by_kind_rounding_and_negative_stock(env):
    svc = service(env)
    receive(env, 1, 10, 15, d=D0)
    receive(env, 2, 10, 45, wh=env["branch"], d=D1)
    receive(env, 3, "2.125", 15, kind="statement", d=D1)
    assert svc.report(D0)["value"] == 150
    r = svc.report(D1)
    assert r["invoice"] == 600 and r["statement"] == Decimal("31.88")
    assert sorted(x["value"] for x in r["rows"]) == [Decimal("31.88"), 300, 300]
    from tests.test_stock_transfers import sell as issue
    issue(env, 4, 12, env["main"], d=D2)
    assert svc.report(D2, warehouse_id=env["main"], stock_kind="invoice")["value"] == -60


def test_permissions_before_queries(env):
    svc = service(env)
    for code in (svc.PERM + ".view", svc.SHOW_COST, svc.PERM + ".export"):
        SESSION.start({"id": 1}, {code})
        with pytest.raises(PermissionDenied):
            svc.report(D1)
        with pytest.raises(PermissionDenied):
            svc.choices()


def test_screen_details_paging_reconciliation_and_export(env, qapp, tmp_path, monkeypatch):
    from app.ui.screens import stock_valuation_screen as ui
    from app.ui.screen_registry import SCREEN_FACTORIES

    assert "stock_valuation" in SCREEN_FACTORIES
    svc = service(env)
    sample(env)
    SESSION.start({"id": 1}, {svc.PERM + ".view", svc.PERM + ".export", svc.SHOW_COST})
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    screen = ui.StockValuationScreen(svc, today=D2)
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.resize(1280, 730)
    screen.show()
    qapp.processEvents()
    try:
        assert screen.result["gap"] == 0 and screen.item_edit.currentData() == 0
        assert screen.cards["value"].text() == "985.00"
        assert screen.breakdown.rowCount() == 3 and screen.match_panel.isVisible()
        seen = []
        monkeypatch.setattr(ui.QDialog, "exec", lambda d: seen.append(d.findChild(ui.DataTable).rows))
        screen.table.cellClicked.emit(0, 0)
        assert len(seen[0]) == 4  # كل سطور الصنف + الإجمالي
        screen.next_button.click()
        assert screen.page == 2
        screen.set_column_visible("cost", False)
        path = tmp_path / "valuation.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        screen.export_excel()
        wb = load_workbook(path)
        rows = list(wb.active.values)
        assert len(rows) == 6 and rows[-1][-1] == 985
        assert "متوسط التكلفة" not in rows[0] and len(wb.sheetnames) == 2
        assert wb.worksheets[1].cell(wb.worksheets[1].max_row, 2).value == 0
        screen.item_edit.set_value(env["item2"])
        assert screen.result["value"] == 85 and not screen.match_panel.isVisible()
        assert screen.breakdown.rowCount() == 0 and not screen.amounts["accounts"].text()
        screen.export_excel()
        part = load_workbook(path)
        assert len(part.sheetnames) == 1 and list(part.active.values)[-1][-1] == 85
        screen.to_edit.setDate(QDate(D1.year, D1.month, D1.day))
        screen.all_button.click()
        assert screen.result["scope"]["date_to"] == D1 and screen.match_panel.isVisible()
        SESSION.reload_permissions({svc.PERM + ".view", svc.SHOW_COST})
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("export"))
        screen.export_excel()
        SESSION.reload_permissions({svc.PERM + ".view", svc.PERM + ".export"})
        screen.run()
        assert screen.result is None and screen.table.rowCount() == screen.breakdown.rowCount() == 0
        assert not screen.export_button.isEnabled()
        assert "التكلفة" in env["shown"][-1]
    finally:
        screen.close()
        screen.deleteLater()


def test_repeating_keeps_custom_plans(env):
    from tests.helpers import check_custom_plans

    sample(env)
    svc = service(env)
    check_custom_plans(env["db"], lambda: svc.report(D2))


def test_sec01_cost_during_save(env, remote_reader, monkeypatch, tmp_path):
    from openpyxl import Workbook
    from app.ui.screens import stock_valuation_screen as ui

    sample(env)
    svc = service(env)
    revoke = remote_reader(svc.PERM + ".view", svc.PERM + ".export", svc.SHOW_COST)
    screen = ui.StockValuationScreen(svc, today=D2)
    path = tmp_path / "valuation.xlsx"
    path.write_bytes(b"old")
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    save = Workbook.save
    calls = []

    def intercept(book, target):
        save(book, target)
        calls.append(True)
        revoke(svc.SHOW_COST)

    try:
        monkeypatch.setattr(Workbook, "save", intercept)
        screen.export_excel()
        assert calls and path.read_bytes() == b"old"
        assert list(tmp_path.iterdir()) == [path]
    finally:
        screen.deleteLater()


def test_bug01_invalid_valuation_filter_clears_breakdown(env, qapp, monkeypatch):
    from PySide6.QtTest import QTest
    from unittest.mock import Mock
    from app.ui.screens.stock_valuation_screen import StockValuationScreen

    svc = service(env)
    sample(env)
    screen = StockValuationScreen(svc, today=D2)
    try:
        assert screen.result
        query = Mock(wraps=svc.report)
        monkeypatch.setattr(svc, "report", query)
        edit = screen.to_edit
        edit.setCurrentSection(edit.Section.DaySection)
        QTest.keyClicks(edit, "31/02/2026")
        screen.run()
        screen.refresh_list()
        assert not query.called and screen.result is None
        screen.export_excel()
        assert not query.called and screen.result is None and not screen.table.rows
        assert not screen.breakdown.rows and not screen.export_button.isEnabled()
        edit.setDate(edit.date())
        assert screen.result and query.called and screen.export_button.isEnabled()
    finally:
        screen.deleteLater()
