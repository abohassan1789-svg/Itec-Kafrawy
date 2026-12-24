"""تقييم المخزون في تاريخ ومطابقته بالقيود المرحّلة."""
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import QDate, Qt

from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.warehouse_balances_service import WarehouseBalancesService
from tests.test_cost_differences import D0, D1, D2, D3, book_all, buy, drift, env, qapp, sell
from tests.test_income_statement import entry
from tests.test_stock_transfers import buy as receive, data, sell as issue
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


def booking_gap(e):
    """10@130 و10@130 واتباع منهم 5 بـ 650، والأستاذ اتقيّد فيه 500 بس ← الأستاذ أعلى من المخزون بـ 150 لحد قيد الفروق."""
    buy(e, 10, 130, D0)
    buy(e, 10, 130, D1)
    invoice = sell(e, 5, D2, cost="130")
    entry(e["db"], D2, "فرق تكلفة المبيعات", [("1105", 150, 0), ("4101", 0, 150)])
    drift(e, "sales_invoice", invoice, -500)


def test_valuation_reconciles_as_of_requested_day(env):
    svc = service(env)
    booking_gap(env)
    book_all(env, D3)
    for day, qty, expected in [(D0, 10, (1300, 1300, 0)), (D1, 20, (2600, 2600, 0)),
                               (D2, 15, (1950, 2100, -150)), (D3, 15, (1950, 1950, 0))]:
        r = svc.report(day)
        assert (r["value"], r["accounts"], r["gap"]) == expected
        assert [(x["cost"], x["qty"]) for x in r["rows"]] == [(130, qty)]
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


def test_value_is_the_sum_of_costs_rounding_and_negative_stock(env):
    """القيمة = كمية كل سعر × السعر (والتقريب لكل سطر)، مش الكمية × متوسط الشركة."""
    svc = service(env)
    receive(env, 1, 10, 15, d=D0)
    receive(env, 2, 10, 45, wh=env["branch"], d=D1)
    receive(env, 3, "2.125", 15, kind="statement", d=D1)
    assert svc.report(D0)["value"] == 150
    r = svc.report(D1)
    assert r["invoice"] == 600 and r["statement"] == Decimal("31.88")
    assert [(x["warehouse_id"], x["stock_kind"], x["cost"], x["value"]) for x in r["rows"]] == [
        (env["main"], "invoice", 15, 150), (env["main"], "statement", 15, Decimal("31.88")),
        (env["branch"], "invoice", 45, 450)]
    issue(env, 4, 12, env["main"], d=D2, cost="15")
    assert svc.report(D2, warehouse_id=env["main"], stock_kind="invoice")["value"] == -30


def layered(e):
    """كابل في الرئيسي 10@100 و5@160 ناقص 7 من الـ 160، وفي الفرع 4@100 · المفتاح 3@20 و−3@30 (الرصيد صفر)."""
    receive(e, 1, 10, 100, d=D0)
    receive(e, 2, 5, 160, d=D0)
    receive(e, 3, 4, 100, wh=e["branch"], d=D0)
    receive(e, 4, 3, 20, it=e["item2"], d=D0)
    issue(e, 5, 7, e["main"], d=D1, cost="160")
    issue(e, 6, 3, e["main"], it=e["item2"], d=D1, cost="30")


def test_line_for_each_cost_and_the_negative_ones(env):
    svc = service(env)
    layered(env)
    r = svc.report(D1)
    assert [(x["item_id"], x["warehouse_id"], x["cost"], x["qty"], x["value"]) for x in r["rows"]] == [
        (env["item"], env["main"], 100, 10, 1000), (env["item"], env["main"], 160, -2, -320),
        (env["item"], env["branch"], 100, 4, 400),
        # الصنف رصيده صفر، بس سعر عليه بضاعة وسعر بالسالب ← الاتنين ظاهرين وقيمتهم في الإجمالي.
        (env["item2"], env["main"], 20, 3, 60), (env["item2"], env["main"], 30, -3, -90)]
    assert (r["count"], r["value"]) == (2, 1050)
    part = svc.report(D1, negative_only=True)
    assert [(x["cost"], x["qty"]) for x in part["rows"]] == [(160, -2), (30, -3)]
    assert (part["count"], part["value"], part["accounts"], part["gap"]) == (2, -410, None, None)
    assert svc.report(D1, negative_only=True, warehouse_id=env["branch"])["rows"] == []
    assert svc.report(D0, negative_only=True)["rows"] == []        # كان موجب في اليوم ده


def test_warehouse_values_add_up_to_company_value(env):
    """مجموع المخازن = قيمة الشركة = حساب المخزون، ولوحة المؤشرات (من الأرصدة الحالية) نفس السطور في كل يوم."""
    from app.services.stock_valuation_service import StockValuationService

    svc = service(env)
    sample(env)
    buy(env, 6, 130, D1)
    sell(env, 2, D2, cost="130")
    for day in (D0, D1, D2, D3):
        r = svc.report(day)
        alone = [svc.report(day, warehouse_id=w["id"])["value"] for w in svc.choices()[1]]
        assert sum(alone) == sum(w["value"] for w in r["warehouses"]) == r["value"] == r["accounts"]
        with env["db"].atomic() as tx:
            current = StockValuationService.calculate(*svc.repository.current_in(tx, day))
        assert current["rows"] == r["rows"] and current["value"] == r["value"]
    assert r["value"] == 985 + 4 * 130


def test_rounding_is_only_piastres_away_from_the_ledger(env):
    """الأستاذ بيقرّب كل حركة، والتقييم بيقرّب رصيد كل سعر ← الفرق قروش ظاهرة في المطابقة، والقيمة = الكمية × السعر."""
    svc = service(env)
    cost = Decimal("33.333333")
    receive(env, 1, 300, cost, d=D0)
    for doc in range(2, 12):
        issue(env, doc, 1, env["main"], d=D1, cost=cost)
    r = svc.report(D1)
    ledger = env["db"].fetch_value("SELECT sum(value) FROM inv.stock_movements")
    assert (r["value"], ledger) == (Decimal("9666.67"), Decimal("9666.70"))


def test_old_movements_without_a_cost_have_a_clear_message():
    from app.services.stock_valuation_service import StockValuationService

    old = dict(item_id=1, warehouse_id=1, stock_kind="invoice", qty=Decimal(5), cost=None)
    with pytest.raises(BusinessError, match="بلا سعر تكلفة"):
        StockValuationService.calculate({}, ([old], None))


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
        assert "سعر التكلفة" not in rows[0] and len(wb.sheetnames) == 2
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


def test_negative_only_filter_on_the_screen(env, qapp, tmp_path, monkeypatch):
    from app.ui.screens import stock_valuation_screen as ui

    layered(env)
    screen = ui.StockValuationScreen(service(env), today=D1)
    screen.setAttribute(Qt.WA_DontShowOnScreen)
    screen.resize(1366, 700)
    screen.show()
    qapp.processEvents()
    try:
        assert ("cost", "سعر التكلفة") in screen.COLUMNS and "متوسط" not in screen.LIST_TITLE
        assert len(screen.table.rows) == 6 and screen.match_panel.isVisible()
        screen.negative_check.setChecked(True)
        assert [r.get("qty") for r in screen.table.rows] == [-2, -3, None]
        assert screen.cards["value"].text() == "-410.00" and not screen.match_panel.isVisible()
        assert screen.all_button.isVisible()
        path = tmp_path / "negative.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        screen.export_excel()
        assert load_workbook(path).sheetnames == [f"السالب فقط {D1:%d-%m-%Y}"]
        request = screen._make_print_request()
        assert request.filters["negative_only"] is True and "السالب فقط" in request.options["scope"]
        screen.all_button.click()
        assert not screen.negative_check.isChecked() and screen.match_panel.isVisible()
        assert "السالب فقط" not in screen._make_print_request().options["scope"]
        screen.negative_check.setChecked(True)
        screen.reset()
        assert not screen.negative_check.isChecked() and len(screen.table.rows) == 6
    finally:
        screen.close()
        screen.deleteLater()


def test_year_closing_with_two_costs_and_a_negative_one(env):
    """إقفال سنة فيها صنف بسعرين منهم سالب: الإقفال كله من القيود، وقيمة المخزون = التقييم = الحساب = لقطة الميزانية."""
    import datetime as dt

    from app.services.year_closing_service import YearClosingService

    db, last = env["db"], dt.date(2025, 12, 31)
    buy(env, 10, 100, dt.date(2025, 3, 1))
    buy(env, 5, 160, dt.date(2025, 4, 1))
    sell(env, 4, dt.date(2025, 5, 1), cost="100")
    sell(env, 7, dt.date(2025, 6, 1), cost="160")                 # السعر ده بقى −2
    closing = YearClosingService(db)
    year = db.fetch_value("SELECT id FROM core.fiscal_years WHERE year_code = '2025'")
    r = closing.review(year)
    assert r["ready"], r["blockers"]
    cogs = [ln["credit"] for ln in r["lines"] if ln["credit"] == 4 * 100 + 7 * 160]
    assert len(cogs) == 1 and r["net_profit"] == 11 * 200 - 1520
    closing.close_year(year, r["fingerprint"])
    v = service(env).report(last)
    assert [(x["cost"], x["qty"], x["value"]) for x in v["rows"]] == [(100, 6, 600), (160, -2, -320)]
    assert (v["value"], v["accounts"], v["gap"]) == (280, 280, 0)
    snap = {b["code"]: Decimal(b["balance"]) for b in db.fetch_value("SELECT balances FROM acc.year_end_closings")}
    assert snap["1105"] == 280
    # السنة الجديدة بتبدأ بنفس الأسعار، والبيع منها بسعره
    sell(env, 1, D1, cost="100")
    after = service(env).report(D1)
    assert (after["value"], after["accounts"], after["gap"]) == (180, 180, 0)


def test_warehouses_screen_values_are_the_valuation(env):
    """قيمة كل مخزن وكارت «قيمة المخزون» في شاشة المخازن = تقييم المخزون (كانت الكمية × متوسط الشركة)."""
    from app.services.warehouse_service import BALANCE_NOTE, WarehouseService

    layered(env)
    warehouses, r = WarehouseService(env["db"]), service(env).report(D1)
    assert {w["warehouse_id"]: w["value"] for w in r["warehouses"]} == {
        w: warehouses.stock_of(w)["value"] for w in (env["main"], env["branch"])} == {env["main"]: 650, env["branch"]: 400}
    assert warehouses.stats()["value"] == r["value"] == 1050
    assert "متوسط" not in BALANCE_NOTE


def test_warehouse_with_only_zero_balances_keeps_its_value(env):
    """كل أصناف المخزن صافيها صفر، بس على سعر موجب وسعر سالب: المخزن بقيمته ومايختفيش."""
    from app.services.warehouse_service import WarehouseService

    receive(env, 1, 3, 20, wh=env["branch"], d=D0)
    issue(env, 2, 3, env["branch"], d=D1, cost="30")
    warehouses = WarehouseService(env["db"])
    assert warehouses.stock_of(env["branch"]) == {"items": 0, "value": -30} and warehouses.stats()["value"] == -30


def test_warehouses_screen_hides_values_without_show_cost(remote_reader, env, qapp, monkeypatch):
    from app.services.warehouse_service import WarehouseService
    from app.ui.screens import warehouses_screen as ui

    layered(env)
    warehouses = WarehouseService(env["db"])
    revoke = remote_reader("inv.warehouses.view", warehouses.SHOW_COST)
    monkeypatch.setattr(ui.messages, "show_error", lambda _p, _t, e: pytest.fail(str(e)))
    s = ui.WarehousesScreen(warehouses)
    try:
        s.fill_form(warehouses.get_warehouse(env["main"]))
        assert s.kpi_values["value"].text() == "1,050.00" and s.value_view.text() == "650.00"
        assert not s.kpi_frames["value"].isHidden() and not s.value_view.isHidden()
        revoke(warehouses.SHOW_COST)
        s.refresh_list()
        s.fill_form(warehouses.get_warehouse(env["main"]))
        assert s.kpi_frames["value"].isHidden() and s.value_view.isHidden()
        assert s.kpi_values["value"].text() == s.value_view.text() == "" and s.items_view.text() == "1"
        assert warehouses.stats()["value"] is None and warehouses.stock_of(env["main"]) == {"items": 1, "value": None}
    finally:
        s.close()
        s.deleteLater()


def test_item_card_lists_its_cost_prices_until_the_permission_is_gone(remote_reader, env, qapp, monkeypatch):
    """كارت الصنف: «سعران» وزر «الأسعار»، والقيمة = تقييم المخزون. اللي بيعرض بس من غير «إظهار التكلفة» بيشوف الكمية."""
    from app.services.item_service import ItemService
    from app.ui.screens import items_screen as ui

    from app.services.opening_stock_service import OpeningStockService

    opening = OpeningStockService(env["db"]).status()
    layered(env)
    receive(env, 7, 2, 95, wh=env["branch"], kind="statement", d=D1)
    items = ItemService(env["db"])
    monkeypatch.setattr(items.opening, "item_line", lambda *a: {
        "line": {"id": 1, "row_version": 1, "qty": Decimal(3), "unit_cost": Decimal("77.5"), "value": Decimal("232.5"),
                 "is_virtual": False}, "others": 0, "warehouse_id": env["main"], "stock_kind": "invoice", **opening})
    r = service(env).report(D1)
    card = items.stock_text(env["item"])
    assert [(p["kind"], p["cost"], p["qty"], p["value"]) for p in card["prices"]] == [
        ("فاتورة", 100, 14, 1400), ("فاتورة", 160, -2, -320), ("بيان", 95, 2, 190)]           # كل المخازن الحقيقية
    assert card["cost"] == "فاتورة: سعران · بيان: 95.00" and card["balance"] == "14 (القيمة 1,270.00)"
    assert sum(p["value"] for p in card["prices"]) == sum(x["value"] for x in r["rows"] if x["item_id"] == env["item"])
    empty = items.stock_text(env["item2"])                          # رصيده صفر وعليه سعر موجب وسعر سالب
    assert empty["balance"] == "0 (القيمة \u2066-30.00\u2069)" and empty["cost"] == "فاتورة: سعران"

    revoke = remote_reader("inv.items.view", items.SHOW_COST)
    monkeypatch.setattr(ui.messages, "show_error", lambda _p, _t, e: pytest.fail(str(e)))
    shown = []
    monkeypatch.setattr(ui.QDialog, "exec", lambda dlg: shown.append(
        [[t.item(i, j).text() for j in range(4)] for t in dlg.findChildren(ui.QTableWidget) for i in range(t.rowCount())]))
    s = ui.ItemsScreen(items)
    try:
        s.fill_form(items.get_item(env["item"]))
        assert s.opening_cost.text() == "77.5" and not s.opening_cost.isHidden()
        assert s.cost_view.text() == card["cost"] and not s.cost_row.isHidden() and s.prices_button.isEnabled()
        s.prices_button.click()
        assert len(shown) == 1 and len(shown[0]) == 4 and "160.00" in shown[0][1] and "1,270.00" in shown[0][3][3]
        revoke(items.SHOW_COST)                                      # اتسحبت من جهاز تاني والكارت مفتوح
        s.prices_button.click()
        assert len(shown) == 1 and s.cost_row.isHidden() and s.cost_view.text() == ""
        assert s.balance_view.text() == "14" and s.opening_cost.isHidden() and s.opening_value.isHidden()
        s.fill_form(items.get_item(env["item"]))
        assert s.opening_qty.text() == "3" and s.opening_cost.text() == ""
        assert not {"unit_cost", "value"} & set(items.opening_line(env["item"])["line"])
        assert items.stock_text(env["item"]) == {"balance": "14", "cost": None, "prices": []}
    finally:
        s.close()
        s.deleteLater()


def test_gap_under_one_pound_is_a_rounding_difference(env, qapp):
    """أقل من جنيه = «فرق تقريب» بلون عادي والرقم ظاهر، ومن جنيه «فيه فرق» — في التقييم ومطابقة حسابات الرقابة."""
    from app.services.control_reconciliation_service import ControlReconciliationService
    from app.services.stock_valuation_service import gap_state
    from app.ui.screens import control_reconciliation_screen, stock_valuation_screen as ui

    assert [gap_state(Decimal(x)) for x in ("0", "0.04", "-0.99", "1", "-1", "150")] == [
        "ok", "rounding", "rounding", "gap", "gap", "gap"]
    layered(env)
    entry(env["db"], D0, "المخزون", [("1105", "1049.96", 0), ("4101", 0, "1049.96")])
    control = ControlReconciliationService(env["db"])

    def look():
        screen = ui.StockValuationScreen(service(env), today=D1)
        other = control_reconciliation_screen.ControlReconciliationScreen(control, today=D1)
        try:
            return (screen.match_title.text(), screen.amounts["gap"].styleSheet(), screen.amounts["gap"].text(),
                    [r for r in other.table.rows if r.get("kind") == "inventory"][0], other.cards["issues"].text())
        finally:
            for s in (screen, other):
                s.close()
                s.deleteLater()

    title, style, text, row, issues = look()
    assert "فرق تقريب" in title and ui.RED not in style and ui.NAVY in style and "0.04" in text
    assert (row["state"], row["status"], row["gap"]) == ("rounding", "فرق تقريب", Decimal("0.04")) and issues == "0"
    r = control.report(D1, group="inventory")
    assert (r["matched"], r["issues"], r["gaps"], r["absolute"]) == (1, 0, 0, Decimal("0.04"))
    assert control.report(D1, group="inventory", status="issues")["rows"] == []
    for status in ("rounding", "ok"):                                          # «مطابق» = عدد الكارت
        assert len(control.report(D1, group="inventory", status=status)["rows"]) == 1
    entry(env["db"], D0, "فرق", [("1105", 0, "0.96"), ("4101", "0.96", 0)])                 # الفرق بقى 1.00
    title, style, _text, row, issues = look()
    assert "فيه فرق" in title and ui.RED in style and row["state"] == "gap" and issues == "1"


def test_small_customer_gap_is_never_rounding(env):
    """التقريب للمخزون بس: سطر عميل مش مربوط بنص جنيه غلطة ربط مش تقريب."""
    from app.services.control_reconciliation_service import _result

    row = _result("customers", "x", Decimal("0.50"), Decimal(0), [], "")
    assert row["state"] == "gap" and row["status"] == "فرق مالي"
