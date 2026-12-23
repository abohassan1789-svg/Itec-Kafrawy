"""كروت لوحة المؤشرات لازم تطابق التقارير الموجودة بالظبط بكل فلتر، واللي الفلتر مالوش علاقة بيه مايطلعش رقم."""
import datetime as dt
from decimal import Decimal

import pytest

from app.security.session import SESSION
from app.services.customer_statement_service import CustomerStatementService
from app.services.errors import BusinessError, PermissionDenied
from app.services.expense_report_service import ExpenseReportService
from app.services.expense_service import ExpenseService
from app.services.kpi_dashboard_service import CARDS, KpiDashboardService, KpiFilters
from app.services.payment_report_service import PaymentReportService
from app.services.project_profitability_service import NO_ENGINEER, ProjectProfitabilityService
from app.services.purchase_report_service import PurchaseReportService
from app.services.purchase_return_service import PurchaseReturnService
from app.services.receipt_report_service import ReceiptReportService
from app.services.sales_report_service import SalesReportService
from app.services.stock_valuation_service import StockValuationService
from app.services.supplier_statement_service import SupplierStatementService
from app.services.voucher_service import VoucherService
from tests.helpers import check_custom_plans
from tests.test_customer_receipt_allocations import D1, D2, D3, env as trade, qapp, receipt, sell
from tests.test_expenses import data as expense, fund
from tests.test_sales_engineers import engineer
from tests.test_supplier_payment_allocations import pay

START, END = dt.date(2026, 1, 1), dt.date(2026, 12, 31)
FLOWS = ("sales", "sales_returns", "purchases", "purchase_returns", "receipts", "payments", "expenses")


@pytest.fixture
def env(trade):
    """أمرين لمهندس واحد (``engineer``) وأمر من غير مهندس، ومستندات من غير أوامر، ومهندس من غير أوامر."""
    db = trade["db"]
    fund(db)
    engineer(db, "مهندس بلا أوامر")
    his = trade["engineer"] = engineer(db, "أحمد اختبار")
    orders = [db.fetch_value(
        "INSERT INTO acc.projects (code, name, cost_center_id, currency_code, customer_id, engineer_id) VALUES "
        "(%s, %s, (SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1), 'EGP', %s, %s) "
        "RETURNING id", [f"Itec-95{i}", f"أمر اختبار {i}", trade[cust], who])
        for i, (cust, who) in enumerate((("cust", his), ("cust2", his), ("cust", None)))]
    trade["orders"] = orders
    buy, common = trade["purchase"], dict(warehouse_id=trade["main"], currency_code="EGP")
    for n, (order, cust) in enumerate(((orders[0], "cust"), (orders[1], "cust2"), (orders[2], "cust"), (None, "cust"))):
        extra = {"project_id": order} if order else {}
        _, sold = sell(trade, [(trade["item"], str(6+n), "150.35")], cust=trade[cust], d=D2, due=D3, **extra)
        trade["ret"].save_draft(None, dict(common, return_date=D3, customer_id=trade[cust], **extra,
                                lines=[dict(source_line_id=sold[0]["id"], qty="1")]), post=True)
        iid = buy.save_draft(None, dict(common, invoice_date=D1, supplier_id=trade["sup"], due_date=D3, **extra,
                             lines=[dict(item_id=trade["item"], qty=str(4+n), unit_price="50")]), post=True)
        PurchaseReturnService(db).save_draft(None, dict(common, return_date=D3, supplier_id=trade["sup"], **extra,
            lines=[dict(source_line_id=buy.get_invoice(iid)["lines"][0]["id"], qty="1")]), post=True)
        trade["rv"].save_draft(None, receipt(trade, str(100+n), cust=trade[cust], **extra), post=True)
        VoucherService("payment", db).save_draft(None, pay(trade, str(30+n), **extra), post=True)
        alloc = dict(alloc_mode="single", project_id=order) if order else {}
        ExpenseService(db).save_draft(None, expense(db, amount=str(60+n), d=D2, has_vat=True, **alloc), post=True)
    trade["rv"].save_draft(None, receipt(trade, "999"))                                   # مسودة ← برّه
    return trade


def cards(db, **filters):
    f = KpiFilters(filters.pop("start", START), filters.pop("end", END), **filters)
    return {c["key"]: c for c in KpiDashboardService(db).cards(f)}


def reports(db, start, end, customer=None, supplier=None, order=None):
    """نفس الأرقام من التقارير نفسها (المهندس مالوش فلتر فيها غير الربحية ← بنجمع أوامره)."""
    own = dict(customer_id=customer), dict(supplier_id=supplier)
    s = SalesReportService(db).report(start, end, project_id=order, **own[0])
    p = PurchaseReportService(db).report(start, end, project_id=order, **own[1])
    r = ReceiptReportService(db).report(start, end, project_id=order, **own[0])
    y = PaymentReportService(db).report(start, end, project_id=order, **own[1])
    e = ExpenseReportService(db).report(start, end, project_id=order)
    out = {"sales": (s["sale"]["total"], s["sale"]["net"], s["sale"]["docs"]),
           "sales_returns": (-s["return"]["total"], -s["return"]["net"], s["return"]["docs"]),
           "purchases": (p["purchase"]["total"], p["purchase"]["net"], p["purchase"]["docs"]),
           "purchase_returns": (-p["return"]["total"], -p["return"]["net"], p["return"]["docs"]),
           "receipts": (r["amount"], None, r["docs"]), "payments": (y["amount"], None, y["docs"]),
           "expenses": (e["amount"], e["net"], e["docs"])}
    out["customers"] = CustomerStatementService(db)._statement(customer, start, end, group_id=order)["end"]
    out["suppliers"] = SupplierStatementService(db)._statement(supplier, start, end, group_id=order)["end"]
    return out


def check(got, want, keys):
    for key in keys:
        assert got[key]["applies"], key
        if key in FLOWS:
            assert (got[key]["value"], got[key]["net"], got[key]["count"]) == want[key], key
        else:
            assert got[key]["value"] == want[key], key


def test_every_card_equals_its_report(env):
    db = env["db"]
    for start, end in ((START, END), (D2, D2), (D3, END), (START, D1)):
        got = cards(db, start=start, end=end)
        assert list(got) == list(CARDS) and all(c["applies"] for c in got.values())
        check(got, reports(db, start, end), (*FLOWS, "customers", "suppliers"))
        stock = StockValuationService(db).report(end)
        assert (got["stock"]["value"], got["stock"]["count"]) == (stock["value"], stock["count"])
        assert sum(u["qty"] for u in got["stock"]["units"]) == sum(r["qty"] for r in stock["rows"])
        profit = ProjectProfitabilityService(db).report(start, end)
        assert (got["profits"]["value"], got["profits"]["net"], got["profits"]["margin"], got["profits"]["count"]) == (
            profit["profit"], profit["revenue"], profit["margin"], len(profit["rows"]))
    assert cards(db)["sales"]["value"] > 0 and cards(db)["purchase_returns"]["value"] > 0


def test_customer_supplier_and_order_filters(env):
    db, order = env["db"], env["orders"][0]
    got = cards(db, customer_id=env["cust"])
    check(got, reports(db, START, END, customer=env["cust"]), ("sales", "sales_returns", "receipts", "customers"))
    assert got["profits"]["value"] == ProjectProfitabilityService(db).report(START, END, customer_id=env["cust"])["profit"]
    assert {k for k, c in got.items() if not c["applies"]} == {
        "purchases", "purchase_returns", "payments", "suppliers", "expenses", "stock"}

    got = cards(db, supplier_id=env["sup"])
    check(got, reports(db, START, END, supplier=env["sup"]), ("purchases", "purchase_returns", "payments", "suppliers"))
    assert {k for k, c in got.items() if c["applies"]} == {"purchases", "purchase_returns", "payments", "suppliers"}

    got = cards(db, project_id=order)
    check(got, reports(db, START, END, order=order), (*FLOWS, "customers", "suppliers"))
    assert got["profits"]["value"] == ProjectProfitabilityService(db).report(START, END, keyword="Itec-950")["profit"]
    assert got["profits"]["count"] == 1 and not got["stock"]["applies"]


def test_engineer_means_the_documents_of_his_orders(env):
    db = env["db"]
    parts = [reports(db, START, END, order=o) for o in env["orders"][:2]]
    got = cards(db, engineer=env["engineer"])
    for key in FLOWS:
        assert got[key]["value"] == sum(p[key][0] for p in parts) and got[key]["via_order"]
        assert got[key]["count"] == sum(p[key][2] for p in parts)
    for key in ("customers", "suppliers"):
        assert got[key]["value"] == sum(p[key] for p in parts) and got[key]["via_order"]
    report = ProjectProfitabilityService(db).report
    assert got["profits"]["value"] == report(START, END, engineer=env["engineer"])["profit"]
    assert not got["profits"]["via_order"] and not got["stock"]["applies"]
    rest, plain = cards(db, engineer=NO_ENGINEER), reports(db, START, END, order=env["orders"][2])
    check(rest, plain, (*FLOWS, "customers", "suppliers"))
    assert rest["profits"]["value"] == report(START, END, engineer=NO_ENGINEER)["profit"] and rest["sales"]["via_order"]
    both = cards(db, engineer=env["engineer"], project_id=env["orders"][1], customer_id=env["cust2"])
    assert both["sales"]["value"] == parts[1]["sales"][0]
    none = cards(db, engineer=env["engineer"], project_id=env["orders"][2])          # أمر مش بتاعه ← صفر مش الكل
    assert none["sales"]["value"] == none["customers"]["value"] == none["profits"]["value"] == 0


def test_blocked_card_has_no_number_and_no_query(env, monkeypatch):
    from app.repositories.kpi_dashboard_repository import KpiDashboardRepository
    monkeypatch.setattr(KpiDashboardRepository, "stock", lambda *a: pytest.fail("استعلام لكارت مالوش علاقة"))
    card = cards(env["db"], supplier_id=env["sup"], engineer=env["engineer"])["stock"]
    assert card["blocked"] == ("supplier_id", "engineer") and card["value"] is None
    assert "المورد" in card["note"] and "مهندس المبيعات" in card["note"]


def test_permissions_dates_and_repeat(env):
    db = env["db"]
    check_custom_plans(db, lambda: cards(db, customer_id=env["cust"], engineer=env["engineer"]))
    with pytest.raises(BusinessError):
        cards(db, start=END, end=START)
    SESSION.start({"id": 1}, {"rep.sales_report.view", "rep.stock_valuation.view"})
    assert list(cards(db)) == ["sales", "sales_returns"]             # المخزون محتاج «إظهار التكلفة والربح» كمان
    SESSION.start({"id": 1}, {"rep.stock_valuation.view", StockValuationService.SHOW_COST})
    assert list(cards(db)) == ["stock"]
    SESSION.start({"id": 1}, set())
    with pytest.raises(PermissionDenied):
        cards(db)


def test_one_snapshot_while_another_device_posts(env):
    """الكروت بتطلع واحد ورا التاني، ومستند اتسجّل في النص مايدخلش في كارت ويفوت التاني."""
    from app.database.db import Database
    db = env["db"]
    before = cards(db)
    stream = KpiDashboardService(Database(db.settings)).cards(KpiFilters(START, END))
    got = [next(stream)]
    sell(env, [(env["item"], "3", "200")], d=D2, due=D3)
    env["rv"].save_draft(None, receipt(env, "77"), post=True)
    got += list(stream)
    assert {c["key"]: c["value"] for c in got} == {k: c["value"] for k, c in before.items()}
    assert cards(db)["customers"]["value"] == before["customers"]["value"] + Decimal("684") - 77
