"""مهندسين المبيعات في القوائم المالية والمطابقة (12ب، المرحلة 12): نفس الرقم في الميزان وقائمة الدخل والميزانية والتدفقات
وحقوق الملكية وإقفال السنة ومطابقة حسابات الرقابة.

الحركات (وهمية): «أحمد» له رصيد أول المدة 2,000 ونسبة يناير 15,000، واتسدد له 6,000 من الخزينة و4,000 من البنك ← الباقي له
7,000. «سامي» عليه 500 رصيد أول المدة وبس. فحساب المستحقات 6,500 دائن.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.services.balance_sheet_service import BalanceSheetService
from app.services.cash_flow_service import CashFlowService
from app.services.control_reconciliation_service import ControlReconciliationService
from app.services.engineer_statement_service import EngineerStatementService
from app.services.equity_statement_service import EquityStatementService
from app.services.income_statement_service import IncomeStatementService
from app.services.sales_engineer_service import SalesEngineerService
from app.services.trial_balance_report_service import TrialBalanceReportService
from app.services.year_closing_service import YearClosingService
from tests.test_control_reconciliation import unguarded_entry
from tests.test_engineer_commission_posting import lines as commission_lines
from tests.test_engineer_commission_posting import paid as commission
from tests.test_engineer_commissions import D, FEB, JAN, env, job, one, order, qapp, sale  # noqa: F401
from tests.test_engineer_payments import bank, pay
from tests.test_sales_engineers import default

START, END, PAID_ON = D(2026, 1, 1), D(2026, 12, 31), D(2026, 6, 30)


def figures(db):
    """أرقام القوائم الخمسة قبل أو بعد حركة."""
    tb = TrialBalanceReportService(db).report(START, END)
    return {"tb": tb, "is": IncomeStatementService(db).statement(START, END), "bs": BalanceSheetService(db).statement(END),
            "cf": CashFlowService(db).report(START, END, page_size=None), "eq": EquityStatementService(db).report(START, END)}


def balanced(f):
    """كل قايمة مقفولة لوحدها، والقوايم مقفولة على بعضها."""
    assert f["tb"]["balanced"] and f["bs"]["balanced"] and f["cf"]["difference"] == 0
    assert f["is"]["totals"]["np"] == f["bs"]["totals"]["profit"] == f["eq"]["profit"]
    assert sum(f["eq"]["ending"].values()) == f["bs"]["totals"]["eq"] == f["eq"]["control"]
    assert f["cf"]["closing"] == f["bs"]["totals"]["cash"]


def tb_row(f, account_id):
    return f["tb"]["accounts"][account_id]


def row(f, statement, account_id):
    return next((r for r in f[statement]["rows"] if r.get("account_id") == account_id), None)


@pytest.fixture()
def books(job):
    db, service = job["db"], SalesEngineerService(job["db"])
    job["due"], job["cost"] = default(db, "eng_payable"), default(db, "eng_commission")
    job["before"] = figures(db)
    db_row = db.fetch_one("SELECT row_version FROM party.sales_engineers WHERE id = %s", [job["eng"]])

    def save(engineer_id, name, amount, side, version=None):
        data = {"name_ar": name, "phone": "", "address": "", "opening_amount": amount, "opening_side": side, "opening_date": START}
        return service.save_engineer(engineer_id, data, version) if engineer_id else service.save_engineer(None, data)

    save(job["eng"], "أحمد علي", "2000", "cr", db_row["row_version"])
    job["sami"] = save(None, "سامي حسن", "500", "dr")
    job["cid"] = commission(db, job["pid"], JAN)
    pay(db, job["eng"], 6000)
    pay(db, job["eng"], 4000, source_kind="bank", source_id=bank(db))
    return job


def test_every_statement_shows_the_same_balance_and_closes(books):
    db, before, after = books["db"], books["before"], figures(books["db"])
    balanced(before)
    balanced(after)
    due, cost = books["due"]["id"], books["cost"]["id"]
    # الميزان: المستحقات 6,500 دائن، والمصروف 15,000 مدين
    assert (tb_row(after, due)["debit"], tb_row(after, due)["credit"]) == (10500, 17000)
    assert tb_row(after, cost)["debit"] == 15000
    # قائمة الدخل: مصروف تشغيل 15,000 بس — لا السداد ولا رصيد أول المدة ليهم أثر على الربح
    assert row(after, "is", cost)["amount"] == -15000 and row(after, "is", cost)["section"] == "opex"
    assert after["is"]["totals"]["np"] - before["is"]["totals"]["np"] == -15000
    assert after["is"]["totals"]["gp"] == before["is"]["totals"]["gp"]
    # الميزانية: خصوم متداولة
    assert row(after, "bs", due)["amount"] == 6500
    assert after["bs"]["totals"]["cl"] - before["bs"]["totals"]["cl"] == 6500
    assert after["bs"]["totals"]["ca"] - before["bs"]["totals"]["ca"] == -10000
    # حقوق الملكية: النسبة من الربح، وفرق رصيد أول المدة (2,000 − 500) على «أرصدة افتتاحية»
    change = {k: after["eq"]["ending"][k] - before["eq"]["ending"][k] for k in after["eq"]["ending"]}
    assert (change["profit"], change["other"]) == (-15000, -1500)


def test_cash_flow_names_the_payment_as_an_operating_payment(books):
    db = books["db"]
    after = CashFlowService(db).report(START, END, page_size=None)
    rows = [r for r in after["rows"] if r.get("source_type") == "engineer_payment"]
    assert [(r["item"], r["activity"], r["payment"]) for r in rows] == [
        ("سداد مهندسين المبيعات", "op", 6000), ("سداد مهندسين المبيعات", "op", 4000)]
    assert after["payments"] - books["before"]["cf"]["payments"] == 10000
    assert not [r for r in after["rows"] if r.get("source_type") in ("engineer_commission", "engineer_opening")]


def test_negative_commission_stays_balanced(books):
    """فرق مرتجع أكبر من نسبة الفترة: المصروف بيقل، والمستحقات بتقل."""
    db, pid = books["db"], books["pid"]
    sale(books, pid, "2026-01-25", -50000)
    sale(books, pid, "2026-02-10", 20000)
    first = figures(db)
    cid = commission(db, pid, FEB)
    assert commission_lines(db, cid)[0][2:] == (0, 900)
    after = figures(db)
    balanced(after)
    assert row(after, "is", books["cost"]["id"])["amount"] == -14100
    assert row(after, "bs", books["due"]["id"])["amount"] == 5600
    assert after["is"]["totals"]["np"] - first["is"]["totals"]["np"] == 900


def test_closing_the_year_ends_the_expense_and_keeps_the_balances(books, monkeypatch):
    """5302 بيتقفل على المحتجزة، ورصيد كل مهندس بيكمّل في السنة الجديدة زي ما هو."""
    db = books["db"]
    due, cost = books["due"]["id"], books["cost"]["id"]
    db.execute("DELETE FROM acc.journal_entries WHERE status = 'draft'")
    service = YearClosingService(db)
    years = {r["year_code"]: r["id"] for r in service.years()}
    service.close_year(years["2025"])
    monkeypatch.setattr(service.repository, "today", lambda ex=None: D(2027, 1, 2))
    with db.atomic() as tx:
        review = service._review(tx, years["2026"])
    line = next(l for l in review["lines"] if l["code"] == books["cost"]["code"])
    assert (line["debit"], line["credit"]) == (0, 15000)
    assert not review["blockers"]
    assert not [l for l in review["lines"] if l["code"] == books["due"]["code"]]
    sheet = {r["account_id"]: r["balance"] for r in service.repository.balance_sheet(review["year"])}
    assert sheet[due] == -6500 and cost not in sheet
    jan = D(2027, 1, 31)
    assert tb_row({"tb": TrialBalanceReportService(db).report(D(2027, 1, 1), jan)}, due)["prev"] == -6500
    assert row({"bs": BalanceSheetService(db).statement(jan)}, "bs", due)["amount"] == 6500
    assert row({"is": IncomeStatementService(db).statement(D(2027, 1, 1), jan)}, "is", cost) is None


def test_commission_of_a_past_year_is_closed_for_real(job):
    """القيد نفسه: القاعدة بتقبل سطر إقفال 5302 من غير مركز تكلفة ولا مهندس."""
    db, pid = job["db"], job["pid"]
    sale(job, pid, "2025-11-10", 100000)
    commission(db, pid, (D(2025, 11, 1), D(2025, 11, 30)), commission_date=D(2025, 12, 31))
    service = YearClosingService(db)
    year = next(r["id"] for r in service.years() if r["year_code"] == "2025")
    service.close_year(year)
    code = {k: default(db, k) for k in ("eng_payable", "eng_commission")}
    closing = db.fetch_all("SELECT a.code, l.debit, l.credit FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id "
                           "JOIN acc.accounts a ON a.id = l.account_id WHERE j.source_type = 'year_closing'")
    assert [(r["debit"], r["credit"]) for r in closing if r["code"] == code["eng_commission"]["code"]] == [(0, 3000)]
    assert code["eng_payable"]["code"] not in {r["code"] for r in closing}
    after = figures(db)
    balanced(after)
    assert row(after, "bs", code["eng_payable"]["id"])["amount"] == 3000


# ---- مطابقة حسابات الرقابة ---------------------------------------------------------------------------
def test_reconciliation_matches_the_engineers_screen_and_statement(books):
    db = books["db"]
    svc = ControlReconciliationService(db)
    assert list(svc.groups())[:3] == ["customers", "suppliers", "engineers"]
    result = svc.report(END, group="engineers")
    r = result["rows"][0]
    assert (result["count"], r["group"], r["side"], r["state"], r["note"]) == (
        1, "مهندسين المبيعات", "دائن", "ok", "كل السطور مربوطة")
    assert r["item"] == f"{books['due']['code']} — {books['due']['name_ar']}"
    assert r["ledger"] == r["detail"] == 6500 == SalesEngineerService(db).overview()["totals"]["left"]
    assert [(b["holder"], b["balance"]) for b in r["balances"]] == [("ENG-001 — أحمد علي", 7000), ("ENG-002 — سامي حسن", -500)]
    his = EngineerStatementService(db).report(START, END, engineer_id=books["eng"])
    assert his["balance"] == his["ledger"] == 7000
    full = svc.details(END, r)
    assert (len(full["lines"]), full["movements"][-1]["running"]) == (5, 0)
    assert {l["holder"] for l in full["lines"]} == {"ENG-001 — أحمد علي", "ENG-002 — سامي حسن"}
    # لحد يوم قبل النسبة والسداد: الأرصدة الافتتاحية بس · وقبل أول حركة مفيش سطر
    assert svc.report(D(2026, 6, 29), group="engineers")["rows"][0]["ledger"] == 1500
    assert svc.report(D(2025, 12, 31), group="engineers")["rows"] == []
    assert svc.report(END, keyword="مهندسين")["count"] == 1
    assert [x["kind"] for x in svc.report(END)["rows"]].count("engineers") == 1


@pytest.mark.parametrize("amounts,state,text", [
    ([(0, 40)], "gap", "سطر دائن بلا مهندس مبيعات"), ([(0, 40), (40, 0)], "review", "سطران بلا مهندس مبيعات"),
    ([(0, 40), (0, 5), (0, 1)], "gap", "سطور بلا مهندس مبيعات (عددها 3)")])
def test_reconciliation_finds_lines_without_an_engineer(books, amounts, state, text):
    db, code = books["db"], books["due"]["code"]
    net = sum(c - d for d, c in amounts)
    for debit, credit in amounts:
        unguarded_entry(db, PAID_ON, "سطر قديم", [(code, debit, credit), ("4101", credit, debit)])
    svc = ControlReconciliationService(db)
    short, full = svc.report(END, group="engineers")["rows"][0], svc.report(END, group="engineers", details=True)["rows"][0]
    assert (short["state"], short["missing"], short["ledger"], short["detail"]) == (state, len(amounts), 6500 + net, 6500)
    assert text in short["note"]
    assert {k: repr(v) for k, v in short.items() if k != "account_id"} == {
        k: repr(v) for k, v in full.items() if k not in ("lines", "movements")}
