"""إعادة تقييم العملات بتقيّم اللي هيتقبض أو يتدفع بالعملة بس (خزائن · بنوك · أطراف) — من فواتير وسندات البرنامج نفسها.

الإيراد والمخزون والضريبة والخصم والمصروف بيفضلوا بسعر يوم المستند، مع إن سطورهم عليها عملة (قرار المستخدم 2026-12-25)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.services.expense_service import ExpenseService
from app.services.fx_revaluation_service import FxRevaluationService
from app.services.year_closing_service import YearClosingService
from tests.test_customer_receipt_allocations import env, qapp, receipt, sell  # noqa: F401
from tests.test_expenses import data as expense

D_ = Decimal
MARCH, DAY = dt.date(2026, 3, 1), dt.date(2026, 3, 5)


@pytest.fixture()
def fx(env):  # noqa: F811
    """سعر آخر مارس 50، والمستندات كلها بسعر 48."""
    env["db"].execute("INSERT INTO core.exchange_rates (currency_id, rate_date, rate) "
                      "SELECT id, '2026-03-31', 50 FROM core.currencies WHERE code = 'USD'")
    return env


def usd_sale(env, **kw):  # noqa: F811
    return sell(env, [(env["item"], "1", "100")], cust=env["usd_cust"], currency_code="USD", fx_rate="48", d=DAY, **kw)[0]


def revalued(db):
    return [(r["kind"], r["account_code"], r["balance_fc"], r["diff"])
            for r in FxRevaluationService(db).compute(MARCH)["lines"]]


def posted(db):
    """يرحّل تقييم مارس ← سطور القيد (الحساب، مدين، دائن)."""
    svc = FxRevaluationService(db)
    svc.post(svc.save_draft(MARCH))
    return [(r["code"], r["debit"], r["credit"]) for r in db.fetch_all(
        "SELECT a.code, l.debit, l.credit FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
        "JOIN acc.accounts a ON a.id = l.account_id WHERE e.source_type = 'fx_revaluation' ORDER BY l.line_no")]


def test_credit_sale_revalues_customer_only(fx):
    usd_sale(fx, discount_amount="10")                                   # 90$ + ض.ق.م 12.60 = 102.60$
    assert revalued(fx["db"]) == [("customer", "1103", D_("102.60"), D_("205.20"))]
    assert posted(fx["db"]) == [("1103", D_("205.20"), 0), ("4304", 0, D_("205.20"))]


def test_cash_sale_collected_in_pounds_leaves_nothing_to_revalue(fx):
    usd_sale(fx, pay_kind="cash", source_kind="treasury", treasury_id=fx["egp_box"])
    assert revalued(fx["db"]) == []


@pytest.mark.parametrize("kind", ["treasury", "bank"])
def test_collected_dollars_are_revalued_where_they_are(fx, kind):
    fx["db"].execute("UPDATE cash.bank_accounts SET currency_code = 'USD' WHERE id = %s", [fx["bank"]])
    iid = usd_sale(fx, tax=fx["vat0"])
    source = {"treasury": {"treasury_id": fx["usd_box"]},
              "bank": {"source_kind": "bank", "treasury_id": None, "bank_account_id": fx["bank"]}}[kind]
    fx["rv"].save_draft(None, receipt(fx, "100", [(iid, "100")], cust=fx["usd_cust"], currency_code="USD",
                                      fx_rate="49", d=dt.date(2026, 3, 10), **source), post=True)
    assert [(k, fc, diff) for k, _code, fc, diff in revalued(fx["db"])] == [(kind, D_("100.00"), D_("100.00"))]


def test_purchase_revalues_supplier_and_keeps_stock_value(fx):
    db = fx["db"]
    fx["purchase"].save_draft(None, {
        "invoice_date": DAY, "supplier_id": fx["sup"], "warehouse_id": fx["main"], "currency_code": "USD",
        "fx_rate": "48", "due_date": DAY,
        "lines": [{"item_id": fx["item"], "qty": "10", "unit_price": "100", "tax_code_id": fx["vat14"]}]}, post=True)
    assert revalued(db) == [("supplier", "2101", D_("-1140.00"), D_("-2280.00"))]
    assert posted(db) == [("2101", 0, D_("2280.00")), ("5404", D_("2280.00"), 0)]


def test_expense_paid_in_dollars_revalues_treasury_only(fx):
    db = fx["db"]
    iid = usd_sale(fx, tax=fx["vat0"])
    fx["rv"].save_draft(None, receipt(fx, "100", [(iid, "100")], cust=fx["usd_cust"], currency_code="USD",
                                      fx_rate="48", treasury_id=fx["usd_box"], d=DAY), post=True)
    ExpenseService(db).save_draft(None, expense(db, "40", d=DAY, treasury_id=fx["usd_box"], currency_code="USD",
                                                fx_rate="48"), post=True)
    assert [(k, fc, diff) for k, _code, fc, diff in revalued(db)] == [("treasury", D_("60.00"), D_("120.00"))]


def closing_alert(db):
    year = db.fetch_value("SELECT id FROM core.fiscal_years WHERE year_code = '2026'")
    return [c["text"] for c in YearClosingService(db).review(year)["checks"] if "عملة أجنبية" in c["text"]]


def test_year_closing_alert_lists_only_what_gets_revalued(fx):
    usd_sale(fx)
    (text,) = closing_alert(fx["db"])
    assert "1103" in text and "2103" not in text


def test_year_closing_has_no_alert_when_nothing_gets_revalued(fx):
    usd_sale(fx, pay_kind="cash", source_kind="treasury", treasury_id=fx["egp_box"])
    assert closing_alert(fx["db"]) == []
