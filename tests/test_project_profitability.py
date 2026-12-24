"""مطابقة ربحية أمر التوريد مع القيود وقائمة الدخل."""
import csv
import datetime as dt
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.security.session import SESSION
from app.services import navigation_service as nav
from app.services.errors import BusinessError, PermissionDenied
from app.services.income_statement_service import IncomeStatementService
from app.services.project_profitability_service import NO_ENGINEER, ProjectProfitabilityService, details
from app.services.purchase_return_service import PurchaseReturnService
from tests.test_customer_receipt_allocations import D1, D2, D3, env as trade, sell
from tests.test_expenses import D, data, env as expenses, fund, multi
from tests.test_income_statement import Y0, Y1, entry, env, qapp
from tests.test_purchase_invoices import item
from tests.test_sales_engineers import engineer


def check_profit(db, result):
    statement = IncomeStatementService(db)
    for row in result["rows"]:
        other = statement.statement(result["date_from"], result["date_to"], project_id=row["id"])
        assert row["profit"] == other["totals"]["npat"]
    assert result["profit"] == sum(l["credit"]-l["debit"] for l in result["lines"])
    assert result["cost"] == sum(l["debit"]-l["credit"] for l in details(result, "cost"))


def test_scope_dates_returns_and_drafts(env):
    db = env["db"]
    svc = ProjectProfitabilityService(db)
    dim = {"prj": env["prj"], "cc": env["cc_b"]}
    entry(db, Y0, "مسودة", [("4101", 0, 2500, dim), ("110101", 2500, 0)], post=False)
    r = svc.report(Y0, Y1)
    assert len(r["rows"]) == 1 and len(r["lines"]) == 4
    assert (r["revenue"], r["cogs"], r["direct"], r["profit"]) == (9500, 6000, 250, 3250)
    assert r["margin"] == Decimal(3250)/9500
    check_profit(db, r)
    assert svc.report(D1, D1)["revenue"] == -500 and svc.report(D1, D1)["margin"] is None
    assert svc.report(Y0, Y1, keyword="prj-i", customer_id=0)["profit"] == 3250
    assert not svc.report(Y0, Y1, keyword="غير موجود")["rows"]
    with pytest.raises(BusinessError):
        svc.report(Y1, Y0)


def test_closing_keeps_prior_profit(env):
    from app.services.year_closing_service import YearClosingService

    db = env["db"]
    start, end = dt.date(2025, 1, 1), dt.date(2025, 12, 31)
    dim = {"prj": env["prj"], "cc": env["cc_b"]}
    entry(db, end, "إيراد آخر السنة", [("4101", 0, 450, dim), ("110101", 450, 0)])
    YearClosingService(db).close_year(db.fetch_value("SELECT id FROM core.fiscal_years WHERE year_code = '2025'"))
    result = ProjectProfitabilityService(db).report(start, end)
    assert result["profit"] == 450 and len(result["lines"]) == 1
    check_profit(db, result)


def test_shared_expense_actual_shares_and_vat(expenses):
    db, exp, p = expenses["db"], expenses["svc"], expenses["p"]
    svc = ProjectProfitabilityService(db)
    fund(db)
    exp.save_draft(None, data(db, amount="600", alloc_mode="single", project_id=p[0]), post=True)
    exp.save_draft(None, data(db, amount="777"), post=True)
    eid = exp.save_draft(None, multi(expenses, "1000", [(0, "300.25"), (1, "699.75")],
                                     type_code="EXT-005", has_vat=True), post=True)
    r = svc.report(D, D)
    assert len(r["lines"]) == 3 and r["direct"] == 600 and r["shared"] == 1000
    assert r["profit"] == -1600 and r["margin"] is None and r["counts"][-1] == 2
    check_profit(db, r)
    assert svc.report(D, D, keyword="901")["shared"] == Decimal("300.25")
    assert len(svc.report(D, D, outcome=1)["rows"]) == 0
    exp.unpost(eid)
    assert svc.report(D, D)["profit"] == -600


def test_posted_sales_purchase_and_returns(trade):
    db = trade["db"]
    pid = db.fetch_value("INSERT INTO acc.projects (code, name, cost_center_id, currency_code, customer_id) "
                         "VALUES ('Itec-904','أعمال الموقع',(SELECT id FROM acc.cost_centers WHERE is_leaf "
                         "AND is_active ORDER BY code LIMIT 1),'EGP',%s) RETURNING id", [trade["cust"]])
    svc = ProjectProfitabilityService(db)
    assert svc.customers()[0]["id"] == trade["cust"]
    service_item = item(db, "خدمات خارجية", service=True)
    buy = trade["purchase"]
    iid = buy.save_draft(None, dict(invoice_date=D1, warehouse_id=trade["main"], supplier_id=trade["sup"],
                                    currency_code="EGP", due_date=D3, project_id=pid,
                                    lines=[dict(item_id=trade["item"], qty="10", unit_price="50"),
                                           dict(item_id=service_item, qty="2", unit_price="100")]), post=True)
    assert svc.report(D1, D1)["cost"] == 200
    _, sold = sell(trade, [(trade["item"], "10", "150")], d=D2, project_id=pid, discount_amount="100")
    r = svc.report(D1, D2, customer_id=trade["cust"])
    assert (r["revenue"], r["cogs"], r["buy"], r["profit"]) == (1400, 500, 200, 700)
    check_profit(db, r)
    service_line = next(l for l in buy.get_invoice(iid)["lines"] if l["item_id"] == service_item)
    common = dict(return_date=D3, warehouse_id=trade["main"], project_id=pid, currency_code="EGP")
    PurchaseReturnService(db).save_draft(None, dict(common, supplier_id=trade["sup"],
        lines=[dict(source_line_id=service_line["id"], qty="1")]), post=True)
    trade["ret"].save_draft(None, dict(common, customer_id=trade["cust"],
        lines=[dict(source_line_id=sold[0]["id"], qty="2")]), post=True)
    r = svc.report(D1, D3)
    assert (r["revenue"], r["cogs"], r["buy"], r["profit"]) == (1120, 400, 100, 620)
    check_profit(db, r)
    assert svc.report(D1, D3, customer_id=0)["rows"] == []


def test_permissions_and_menu(env):
    from app.ui.screen_registry import SCREEN_FACTORIES
    svc = ProjectProfitabilityService(env["db"])
    target = "project_profitability"
    assert target in SCREEN_FACTORIES
    SESSION.start({"id": 1}, {"rep.sales_report.view", svc.PERM + ".export"})
    assert not nav.find_item(nav.menu_tree(SESSION.can), target)
    with pytest.raises(PermissionDenied):
        svc.report(Y0, Y1)
    with pytest.raises(PermissionDenied):
        svc.customers()
    SESSION.reload_permissions({svc.PERM + ".view"})
    assert nav.find_item(nav.menu_tree(SESSION.can), target)["title"] == "تكلفة وربحية أمر التوريد"
    with pytest.raises(PermissionDenied):
        svc.require_access(export=True)

def setup_orders(env):
    db = env["db"]
    for code, name, state, sales, cost in (("Itec-901", "تركيب", "open", 2000, 400),
                                            ("Itec-902", "نقل", "closed", 0, 125),
                                            ("Itec-903", "توريدات", "cancelled", 400, 400)):
        pid = db.fetch_value("INSERT INTO acc.projects (code, name, cost_center_id, currency_code) "
                             "VALUES (%s,%s,%s,'EGP') RETURNING id", [code, name, env["cc_b"]])
        dim = {"prj": pid, "cc": env["cc_b"]}
        if sales:
            entry(db, Y0, "إيراد", [("4101", 0, sales, dim), ("110101", sales, 0)])
        entry(db, D3, "تكلفة", [("51", cost, 0, dim), ("110101", 0, cost)])
        db.execute("UPDATE acc.projects SET status = %s WHERE id = %s", [state, pid])


def test_margin_order_filters_and_totals(env):
    setup_orders(env)
    svc = ProjectProfitabilityService(env["db"])
    r = svc.report(Y0, Y1, sort="margin")
    assert [p["code"] for p in r["rows"]] == ["Itec-901", "PRJ-I", "Itec-903", "Itec-902"]
    assert r["margin"] == Decimal(4725)/11900
    assert r["counts"] == {1: 2, -1: 1, 0: 1}
    assert svc.report(Y0, Y1, outcome=0, status="cancelled")["rows"][0]["margin"] == 0
    assert svc.report(Y0, Y1, outcome=-1, status="closed")["profit"] == -125
    assert svc.report(Y0, Y1, sort="cost")["rows"][0]["profit"] == 3250
    check_profit(env["db"], r)


def test_screen_details_filters_pages_and_exports(env, qapp, monkeypatch, tmp_path):
    from app.ui.screens import project_profitability_screen as screen
    setup_orders(env)
    monkeypatch.setattr(screen, "PAGE_SIZE", 2)
    s = screen.ProjectProfitabilityScreen(ProjectProfitabilityService(env["db"]), today=Y1)
    s.setAttribute(screen.Qt.WA_DontShowOnScreen)
    s.resize(1100, 650)
    s.show()
    qapp.processEvents()
    try:
        assert not env["shown"] and s.result["profit"] == 4725
        assert "بدون عميل" in s.table.item(0, 0).text()
        assert s.table.rowCount() == 3 and s.table.rows[-1]["profit"] == 4725
        seen = []
        monkeypatch.setattr(screen.QDialog, "exec", lambda d: seen.append(d.findChild(screen.DataTable).rows))
        s.table.cellClicked.emit(0, s.column_keys().index("revenue"))
        assert len(seen[-1]) == 3 and seen[-1][-1]["effect"] == 9500
        s.next_button.click()
        assert s.page == 2
        s.table.cellClicked.emit(2, s.column_keys().index("cost"))
        assert seen[-1][-1]["effect"] == -7175
        s.table.cellClicked.emit(2, s.column_keys().index("profit"))
        assert seen[-1][-1]["effect"] == 4725
        s.set_column_visible("state", False)
        assert "مقفول" not in s.table.item(1, 0).text()
        path = tmp_path / "profit.xlsx"
        monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_button.click()
        book = load_workbook(path)
        assert book.active["C1"].value == "صافي الإيراد" and book.active["J6"].value == 4725
        assert book.active["K6"].number_format == "0.00%"
        assert book.active["K6"].value == pytest.approx(4725/11900)
        assert book["سطور القيود"]["J11"].value == 4725
        book.close()
        path = tmp_path / "profit.csv"
        s.export_button.click()
        with path.open(encoding="utf-8-sig") as f:
            records = list(csv.reader(f))
        assert len(records) == 5 and sum(Decimal(r[-2]) for r in records[1:]) == 4725
        s.outcome_combo.setCurrentIndex(s.outcome_combo.findData(0))
        assert len(s.result["rows"]) == 1 and s.result["profit"] == 0
        s.status_combo.setCurrentIndex(s.status_combo.findData("closed"))
        assert not s.table.rows and not s.export_button.isEnabled()
        s.reset()
        s.sort_combo.setCurrentIndex(s.sort_combo.findData("margin"))
        assert s.table.rows[0]["code"] == "Itec-901"
        s.query.setText("902")
        assert not s.export_button.isEnabled()
        s.run()
        assert s.result["profit"] == -125 and s.cards["margin"].text() == "—"
        s.to_edit.setDate(screen._qdate(Y0-dt.timedelta(days=1)))
        assert not s.table.rows
        s.reset()
        SESSION.start({"id": 1}, {s.service.PERM + ".view"})
        s.refresh_list()
        assert not s.export_button.isEnabled()
        SESSION.reload_permissions(set())
        s.table.cellClicked.emit(0, 0)
        assert not s.result and not s.table.rows and len(seen) == 3
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_sales_engineer_search(env, qapp, monkeypatch, tmp_path):
    """فلتر «مهندس المبيعات» برقم المهندس: اللي عليهم أوامر بس، وبيتحمّلوا وقت البحث بس."""
    from app.ui.dialogs import lookup_dialog
    from app.ui.screens import project_profitability_screen as screen

    setup_orders(env)
    db = env["db"]
    engineer(db, "مهندس بلا أوامر")
    mona, ahmed = engineer(db, "منى اختبار"), engineer(db, "أحمد اختبار")
    for code, who in (("Itec-901", ahmed), ("Itec-902", ahmed), ("Itec-903", mona)):
        db.execute("UPDATE acc.projects SET engineer_id = %s WHERE code = %s", [who, code])
    svc = ProjectProfitabilityService(db)
    rows = svc.engineers()
    assert [(r["id"], r["name"], r["orders"]) for r in rows] == [(ahmed, "أحمد اختبار", 2), (mona, "منى اختبار", 1)]
    assert svc.engineers(rows[1]["id"]) == [rows[1]]
    codes = lambda **kw: [r["code"] for r in svc.report(Y0, Y1, sort="code", **kw)["rows"]]  # noqa: E731
    assert codes(engineer=ahmed) == ["Itec-901", "Itec-902"]
    assert codes(engineer=NO_ENGINEER) == ["PRJ-I"] and len(codes()) == 4
    assert codes(engineer=mona, status="open") == []
    check_profit(db, svc.report(Y0, Y1, engineer=mona))

    loads = []
    original = svc.engineers
    monkeypatch.setattr(svc, "engineers", lambda *a: loads.append(a) or original(*a))
    s = screen.ProjectProfitabilityScreen(svc, today=Y1)
    try:
        assert not loads and s.engineer_edit.text() == "كل المهندسين" and len(s.result["rows"]) == 4
        assert not isinstance(s.engineer_edit, screen.QComboBox) and s.engineer_edit.completer() is None
        s.engineer_edit.setText("منى")
        s.engineer_edit.editingFinished.emit()                                          # مطابق واحد ← بيتختار
        assert loads and s.engineer_edit.text() == "منى اختبار"
        assert [r["code"] for r in s.result["rows"]] == ["Itec-903"]
        opened = []

        def pick(dialog):
            opened.append(dialog)
            dialog.selected_id = rows[0]["id"]
            return True

        monkeypatch.setattr(lookup_dialog.LookupDialog, "exec", pick)
        s.engineer_find.click()                                                          # 🔍 ← نافذة البحث
        assert opened and {r["code"] for r in s.result["rows"]} == {"Itec-901", "Itec-902"}
        path = tmp_path / "engineer.xlsx"
        monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_button.click()
        book = load_workbook(path)
        assert ("مهندس المبيعات", "أحمد اختبار") in [r[:2] for r in book.active.iter_rows(values_only=True)]
        book.close()
        assert s._make_print_request().filters["engineer"] == ahmed
        s.refresh_screen()
        assert len(s.result["rows"]) == 2                                                # «تحديث» مابيضيّعش الاختيار
        s.engineer_edit.setText("مهندس مش موجود")
        s.engineer_edit.editingFinished.emit()
        with pytest.raises(BusinessError, match="مهندس المبيعات"):
            s._make_print_request()
        s.reset()
        assert s.engineer_edit.text() == "كل المهندسين" and len(s.result["rows"]) == 4
        s.engineer_edit.set_value(screen.NO_ENGINEER)
        assert [r["code"] for r in s.result["rows"]] == ["PRJ-I"]
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_sec01_profit_page(env, qapp, remote_reader):
    from app.ui.screens.project_profitability_screen import ProjectProfitabilityScreen

    setup_orders(env)
    svc = ProjectProfitabilityService(env["db"])
    revoke = remote_reader(svc.PERM + ".view")
    screen = ProjectProfitabilityScreen(svc, today=Y1)
    try:
        assert screen.table.rows
        revoke(svc.PERM + ".view")
        screen.refresh_list()
        assert screen.result is None and not screen.table.rows
    finally:
        screen.deleteLater()


def test_perf01_project_search_filters_before_detail_fetch(env, monkeypatch):
    from app.repositories import project_profitability_repository as repo

    setup_orders(env)
    db = env["db"]
    db.execute("UPDATE acc.projects SET name='أمر توريد' WHERE code='Itec-901'")
    svc = ProjectProfitabilityService(db)
    original = svc.repository.lines
    fetched = []

    def capture(*args, **kwargs):
        rows = original(*args, **kwargs)
        fetched.append([r["code"] for r in rows])
        return rows

    monkeypatch.setattr(svc.repository, "lines", capture)
    options = dict(keyword="  iTEC-901 إمر  ", engineer=NO_ENGINEER, customer_id=0, status="open", sort="cost")
    expected = svc.report(Y0, Y1, **options)
    assert expected["profit"] == 1600 and fetched == [["Itec-901", "Itec-901"]]
    assert not svc.report(Y0, Y1, keyword="لا يوجد")["lines"] and len(fetched) == 1
    with db.atomic():
        assert svc.report(Y0, Y1, **options) == expected
        assert len(fetched[-1]) > 2
    monkeypatch.setattr(repo, "SEARCH_LIMIT", 1)
    assert svc.report(Y0, Y1, **options) == expected
    assert len(fetched[-1]) > 2


def test_perf01_project_rename_between_search_and_lines(env, monkeypatch):
    from app.database.db import Database

    setup_orders(env)
    db = env["db"]
    svc = ProjectProfitabilityService(db)
    other = Database(db.settings)
    original = svc.repository.lines
    expected = svc.report(Y0, Y1, keyword="تركيب")

    def rename(*args, **kwargs):
        assert other.execute("UPDATE acc.projects SET name='اسم جديد' WHERE code='Itec-901'") == 1
        return original(*args, **kwargs)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(svc.repository, "lines", rename)
            assert svc.report(Y0, Y1, keyword="تركيب") == expected
        assert not svc.report(Y0, Y1, keyword="تركيب")["rows"]
        assert svc.report(Y0, Y1, keyword="اسم جديد")["profit"] == 1600
    finally:
        other.close()


def test_project_profit_uses_chosen_cost(trade):
    """صنف بسعرين: تكلفة الأمر = الأسعار اللي اتباعت، في الربحية وقائمة الدخل ولوحة المؤشرات (المتوسط كان 65)."""
    from app.services.kpi_dashboard_service import KpiDashboardService, KpiFilters

    db = trade["db"]
    pid = db.fetch_value("INSERT INTO acc.projects (code, name, cost_center_id, currency_code, customer_id) "
                         "VALUES ('Itec-905','أمر بسعرين',(SELECT id FROM acc.cost_centers WHERE is_leaf "
                         "AND is_active ORDER BY code LIMIT 1),'EGP',%s) RETURNING id", [trade["cust"]])
    for price in ("50", "80"):
        trade["purchase"].save_draft(None, dict(
            invoice_date=D1, warehouse_id=trade["main"], supplier_id=trade["sup"], currency_code="EGP", due_date=D3,
            lines=[dict(item_id=trade["item"], qty="10", unit_price=price)]), post=True)
    trade["sales"].save_draft(None, dict(
        invoice_date=D2, customer_id=trade["cust"], warehouse_id=trade["main"], currency_code="EGP", due_date=D3,
        project_id=pid, lines=[dict(item_id=trade["item"], qty="4", unit_price="150", layer_cost="80"),
                               dict(item_id=trade["item"], qty="1", unit_price="150", layer_cost="50")]), post=True)
    r = ProjectProfitabilityService(db).report(D1, D2)
    assert (r["revenue"], r["cogs"], r["profit"]) == (750, 4 * 80 + 50, 380)
    check_profit(db, r)
    whole = IncomeStatementService(db).statement(D1, D2)["totals"]
    assert (whole["cogs"], whole["npat"]) == (-370, 380)
    card = next(c for c in KpiDashboardService(db).cards(KpiFilters(D1, D2)) if c["key"] == "profits")
    assert (card["value"], card["parts"]["goods"]) == (380, 370)
