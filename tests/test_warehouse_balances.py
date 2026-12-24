"""النموذج الثاني · فاتورة وبيان في مخزن واحد."""
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest

from app.repositories.stock_count_repository import StockCountRepository
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.item_warehouse_balances_service import ItemWarehouseBalancesService
from app.services.stock_valuation_service import StockValuationService
from app.services.warehouse_balances_service import WarehouseBalancesService
from app.ui.common import messages
from app.ui.screen_registry import SCREEN_FACTORIES
from tests.helpers import render_pages
from tests.test_stock_ledger import D1, D2, D3, D4, D5, buy, env, item, sell
from tests.test_stock_valuation import layered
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


def test_price_by_kind_from_the_warehouse_itself_as_of_the_day(env):
    """السعر والقيمة من بضاعة المخزن نفسه: شراء الفرع بسعر تاني مابيغيّرش قيمة الرئيسي."""
    svc = WarehouseBalancesService(env["db"])
    buy(env, 1, 10, 15, D1)
    buy(env, 2, 5, 20, D1, kind="statement")
    buy(env, 3, 10, 25, D2, wh=env["branch"])
    buy(env, 4, 2, 100, D5)
    filters = dict(warehouse_id=env["main"], item_id=env["item"])
    for day in (D1, D2):
        row, = svc.report(day, **filters)["rows"]
        assert (row["invoice_cost"], row["statement_cost"]) == (15, 20)
        assert (row["invoice_value"], row["statement_value"], row["value"]) == (150, 100, 250)
    statement, = svc.report(D2, stock_kind="statement", **filters)["rows"]
    assert statement["value"] == 100 and "invoice_cost" not in statement
    after, = svc.report(D5, **filters)["rows"]
    assert (after["invoice_cost"], after["invoice_value"], after["value"]) == ("سعران", 350, 450)
    assert [tuple(c.values()) for c in after["invoice_costs"]] == [(15, 10, 150), (100, 2, 200)]
    assert after["statement_cost"] == 20


def test_layers_match_stock_valuation_with_negative_and_zero_balance(env):
    """سعرين وسعر بالسالب وصنف رصيده صفر عليه سعر موجب وسعر سالب = تقييم المخزون لنفس المخزن واليوم والنوع."""
    svc = WarehouseBalancesService(env["db"])
    layered(env)
    buy(env, 20, 3, "0.333", D2, kind="statement")
    cable, switch = svc.report(D2, warehouse_id=env["main"])["rows"]
    assert (cable["invoice"], cable["invoice_cost"], cable["invoice_value"], cable["value"]) == (8, "سعران", 680, 681)
    assert [c["value"] for c in cable["invoice_costs"]] == [1000, -320]
    assert (switch["ending"], switch["invoice_cost"], switch["value"]) == (0, "سعران", -30)
    assert (switch["statement_costs"], switch["statement_cost"], switch["statement_value"]) == ([], None, 0)
    valuation = StockValuationService(env["db"])
    for day in (D1, D2):
        for wh in (env["main"], env["branch"]):
            for kind in (None, "invoice", "statement"):
                filters = dict(warehouse_id=wh, stock_kind=kind, item_id=env["item"] if day == D1 else None)
                mine, ref = svc.report(day, **filters), valuation.report(day, **filters)
                assert sum(t["value"] for t in mine["totals"]) == ref["value"]
                assert [(r["id"], k, c["cost"], c["qty"], c["value"]) for r in mine["rows"] for k in mine["kinds"]
                        for c in r[k + "_costs"]] == [
                    (r["item_id"], r["stock_kind"], r["cost"], r["qty"], r["value"]) for r in ref["rows"]]


def test_old_movements_without_a_price_have_a_clear_message(env, monkeypatch):
    svc = WarehouseBalancesService(env["db"])
    old = {(env["item"], "invoice"): [dict(cost=None, qty=Decimal(5))]}
    monkeypatch.setattr(StockCountRepository, "book_layers", lambda *a, **kw: old)
    with pytest.raises(BusinessError, match="بلا سعر تكلفة"):
        svc.report(D1, warehouse_id=env["main"])


def test_screen_print_and_excel_show_the_number_of_prices(env, qapp, monkeypatch, tmp_path):
    from app.ui.screens import warehouse_balances_screen as ui

    CompanyService(env["db"]).seed_logo()
    layered(env)
    dialogs, path = [], tmp_path / "prices.xlsx"
    monkeypatch.setattr(messages, "info", lambda *a: None)
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, e: pytest.fail(str(e)))
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    monkeypatch.setattr(ui.QDialog, "exec", lambda dlg: dialogs.append(dlg.findChildren(ui.DataTable)[0]))
    screen = ui.WarehouseBalancesScreen(WarehouseBalancesService(env["db"]), today=D2)
    try:
        table, keys = screen.table, [key for key, _ in screen.COLUMNS]

        def cell(row, key):
            return table.item(row, keys.index(key))
        assert not any("متوسط" in title for _key, title in screen.COLUMNS) and "متوسط" not in screen.count_label.text()
        assert cell(0, "invoice_cost").text() == "سعران" and cell(0, "invoice_cost").font().underline()
        assert cell(0, "invoice_cost").foreground().color().name().upper() == ui.RED.upper()    # فيهم سعر بالسالب
        assert cell(0, "statement_cost").text() == "—" and cell(2, "invoice_cost").text() == ""
        assert (cell(1, "ending").text(), screen.cards["value"].text()) == ("0", "650.00")
        table.cellClicked.emit(0, 0)
        rows = dialogs[0].rows
        assert [(r["name"], r.get("cost"), r["qty"], r["value"]) for r in rows] == [
            ("فاتورة", 100, 10, 1000), ("فاتورة", 160, -2, -320), ("بيان", None, 0, 0), ("الإجمالي", None, 8, 680)]
        assert [t for _k, t in dialogs[0].columns] == ["النوع", "سعر التكلفة", "الكمية", "القيمة بالجنيه"]
        # الصلاحية اتسحبت والشاشة مفتوحة: كمية النوع بس، من غير تقسيمها على الأسعار.
        with monkeypatch.context() as m:
            m.setattr(WarehouseBalancesService, "can_show_cost", lambda *_: False)
            table.cellClicked.emit(0, 0)
        assert [(r["name"], r["qty"]) for r in dialogs[1].rows] == [("فاتورة", 8), ("بيان", 0), ("الإجمالي", 8)]
        assert dialogs[1].columnCount() == 2
        screen.export_excel()
        sheet = list(load_workbook(path).active.values)
        assert sheet[1][keys.index("invoice_cost")] == "سعران" and sheet[1][keys.index("statement_cost")] is None
        text = "\n".join(render_pages(screen, env["db"], tmp_path / "prices.pdf"))
        assert "سعران" not in text and "متوسط" not in text and "650.00" in text     # الورقة بالأسعار نفسها
        for value in ("100.00", "1,000.00", "160.00", "-320.00", "680.00", "20.00", "30.00", "-90.00", "-30.00"):
            assert value in text, value
        screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["branch"]))
        assert cell(0, "invoice_cost").text() == "100.00" and not cell(0, "invoice_cost").font().underline()
        screen.export_excel()
        assert list(load_workbook(path).active.values)[1][keys.index("invoice_cost")] == 100
        for doc, cost in ((21, 110), (22, 120)):
            buy(env, doc, 1, cost, D2, wh=env["branch"])
        screen.run()
        assert cell(0, "invoice_cost").text() == "3 أسعار"
        assert cell(0, "invoice_cost").foreground().color().name().upper() == "#1559A2"
        screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["main"]))
        screen.item_edit.set_value(env["item2"])     # رصيده صفر وقيمته بالسالب: الإشارة قبل الرقم في الإجمالي والكارت
        assert cell(1, "value").text() == screen.cards["value"].text() == ui.ltr("-30.00")
    finally:
        screen.close()
        screen.deleteLater()


def test_no_cost_data_or_query_for_virtual_or_unauthorized(env, monkeypatch):
    populate(env)
    svc = WarehouseBalancesService(env["db"])
    monkeypatch.setattr(StockCountRepository, "book_layers", lambda *a, **kw: pytest.fail("cost query"))
    for wh in (env["virtual"], env["main"]):
        if wh == env["main"]:
            SESSION.start({"id": 1}, {svc.PERM + ".view", svc.PERM + ".export"})
        res = svc.report(D5, warehouse_id=wh)
        assert not res["show_cost"]
        for row in res["rows"] + res["totals"]:
            assert not any(k.endswith(("cost", "costs", "value")) for k in row)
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
        assert "سعر التكلفة فاتورة" not in sheet[0] and "سعر التكلفة بيان" in sheet[0]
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
