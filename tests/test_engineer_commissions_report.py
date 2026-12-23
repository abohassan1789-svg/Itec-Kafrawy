"""تقرير «صرف نسب مهندسين المبيعات» (12ب، المرحلة 10): سطر لكل مهندس في الحركة · الفترة بتاريخ الصرف · «المسدد» على الأقدم
زي شاشة السداد · الإجمالي = بند «نسبة مهندس المبيعات» في الربحية."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal as M

import pytest

from app.security.session import SESSION
from app.services import permission_registry as reg
from app.services.errors import BusinessError, PermissionDenied
from app.services.project_profitability_service import ProjectProfitabilityService
from app.services.sales_engineer_service import SalesEngineerService
from tests.test_commission_in_profit import manual
from tests.test_engineer_commission_posting import paid
from tests.test_engineer_commissions import (  # noqa: F401
    D, FEB, JAN, MAR, cost, draft, env, job, one, order, qapp, sale, service,
)
from tests.test_engineer_payments import pay
from tests.test_engineer_payments import service as payments
from tests.test_sales_engineers import engineer

YEAR = D(2026, 1, 1), D(2026, 12, 31)


def reports(db):
    from app.services.engineer_commission_report_service import EngineerCommissionReportService
    return EngineerCommissionReportService(db)


def run(db, period=YEAR, **filters):
    return reports(db).report(*period, **filters)


def brief(result):
    return [(r["number"], r["engineer_id"], r["value"], r["settled"]) for r in result["rows"]]


def move(job, name="محمد سعيد", percent=2):
    """أمر «أحمد» يتنقل لمهندس تاني."""
    new = engineer(job["db"], name)
    job["db"].execute("UPDATE acc.projects SET engineer_id = %s, commission_percent = %s WHERE id = %s", [new, percent, job["pid"]])
    return new


@pytest.fixture()
def moved(job):
    """يناير لأحمد 15,000، وبعدها الأمر اتنقل ونزل مرتجع 50,000 على يناير: حركة فبراير 4,000 للجديد و−1,500 على أحمد."""
    db, pid = job["db"], job["pid"]
    paid(db, pid, JAN, commission_date=D(2026, 2, 5))
    job["new"] = move(job)
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 200000)
    cost(job, pid, "2026-02-10", 150000)
    paid(db, pid, FEB, commission_date=D(2026, 3, 5))
    return job


# ---- السطور والفلاتر ------------------------------------------------------------------------------
def test_one_row_per_commission_with_its_figures(job):
    db = job["db"]
    cid = paid(db, job["pid"], JAN)
    r = run(db)
    row, = r["rows"]
    assert (row["commission_id"], row["number"], row["commission_date"], row["old"]) == (cid, "EC-2026-00001", D(2026, 6, 30), False)
    assert (row["engineer"], row["order_code"], row["order_name"]) == ("أحمد علي", "A-1", "أمر وهمي")
    assert (row["date_from"], row["date_to"], row["percent"], row["basis"]) == (*JAN, 3, "revenue")
    assert (row["revenue"], row["cost"], row["profit"], row["value"], row["adjustment"]) == (500000, 380000, 120000, 15000, 0)
    assert (row["settled"], row["full"]) == (0, False)
    assert [r[k] for k in ("revenue", "cost", "profit", "value", "deducted", "settled")] == [500000, 380000, 120000, 15000, 0, 0]
    assert (r["commissions"], r["engineers"], r["orders"]) == (1, 1, 1)


def test_old_period_difference_is_on_its_owner(moved):
    db, old, new = moved["db"], moved["eng"], moved["new"]
    r = run(db)
    assert brief(r) == [("EC-2026-00001", old, 15000, 1500), ("EC-2026-00002", new, 4000, 0), ("EC-2026-00002", old, -1500, None)]
    row = r["rows"][2]                                                      # سطر الفرق: فترته القديمة، ومن غير إيراد ولا تكلفة
    assert row["old"] and (row["date_from"], row["date_to"]) == JAN
    assert [row[k] for k in ("revenue", "cost", "profit", "percent", "basis")] == [None] * 5
    assert (r["revenue"], r["cost"], r["profit"]) == (700000, 530000, 170000)       # الفترة القديمة ماتتحسبش مرتين
    assert (r["value"], r["deducted"], r["settled"]) == (17500, 1500, 1500)
    assert (r["commissions"], r["engineers"], r["orders"]) == (2, 2, 1)
    assert brief(run(db, engineer_id=new)) == [("EC-2026-00002", new, 4000, 0)]
    mine = run(db, engineer_id=old)
    assert [x["value"] for x in mine["rows"]] == [15000, -1500] and mine["engineer"] == "أحمد علي"


def test_two_old_periods_on_one_engineer_share_a_row(job):
    db, pid = job["db"], job["pid"]
    sale(job, pid, "2026-02-10", 100000)
    paid(db, pid, JAN)
    paid(db, pid, FEB)
    move(job)
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-20", 100000)
    paid(db, pid, MAR)
    row = run(db, engineer_id=job["eng"])["rows"][-1]
    assert (row["old"], row["value"], row["date_from"], row["date_to"]) == (True, 1500, JAN[0], FEB[1])
    assert row["sources"] == "EC-2026-00001، EC-2026-00002"


def test_own_difference_stays_in_the_same_row(job):
    db, pid = job["db"], job["pid"]
    paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 200000)
    paid(db, pid, FEB)
    row = run(db)["rows"][1]
    assert (row["old"], row["value"], row["adjustment"], row["sources"]) == (False, 4500, -1500, "EC-2026-00001")


def test_period_is_the_payment_date_not_the_commission_period(moved):
    db = moved["db"]
    assert run(db, JAN)["rows"] == []                                       # عن يناير، بس اتصرفت 5 فبراير
    assert [r["number"] for r in run(db, FEB)["rows"]] == ["EC-2026-00001"]
    assert [r["number"] for r in run(db, (D(2026, 3, 5), D(2026, 3, 5)))["rows"]] == ["EC-2026-00002"] * 2


def test_posted_only(job):
    db, pid = job["db"], job["pid"]
    draft(db, pid, FEB)
    assert run(db)["rows"] == []
    cid = paid(db, pid, JAN)
    assert len(run(db)["rows"]) == 1
    service(db).unpost(cid)
    assert run(db)["rows"] == [] and run(db)["value"] == 0


def test_order_filter(job):
    db, eng = job["db"], job["eng"]
    other = order(job, "A-2", eng)
    sale(job, other, "2026-01-10", 100000)
    paid(db, job["pid"], JAN)
    paid(db, other, JAN)
    r = run(db, project_id=other)
    assert [(x["order_code"], x["value"]) for x in r["rows"]] == [("A-2", 3000)] and r["order"] == "A-2 — أمر وهمي"
    assert run(db, project_id=other, engineer_id=engineer(db, "تاني"))["rows"] == []


def test_losing_order_is_a_zero_row(job):
    db = job["db"]
    pid = order(job, "A-3", job["eng"], percent=10, basis="profit")
    sale(job, pid, "2026-01-10", 1000)
    cost(job, pid, "2026-01-10", 5000)
    paid(db, pid, JAN)
    row, = run(db)["rows"]
    assert (row["value"], row["profit"], row["settled"]) == (0, -4000, None)
    assert "خسران" in " ".join(reports(db).detail(row))


# ---- المسدد ---------------------------------------------------------------------------------------
def same_as_payments(db, *engineers):
    """«المسدد» لكل حركة = تبويب «حساب المهندس» في شاشة السداد، والباقي كله = المتبقي في كروت المهندسين."""
    r = run(db)
    left = {x["id"]: x["left"] for x in SalesEngineerService(db).overview()["rows"]}
    for e in engineers:
        moves = payments(db).movements(e)
        assert {x["commission_id"]: x["settled"] for x in r["rows"] if x["engineer_id"] == e and x["value"] > 0} == {
            m["source_id"]: m["settled"] for m in moves if m["amount"] > 0 and not m["opening"]}
        opening = sum(m["rest"] for m in moves if m["opening"])
        rest = sum(x["value"] - x["settled"] for x in r["rows"] if x["engineer_id"] == e and x["value"] > 0)
        assert rest + opening == max(left[e], 0)


def test_settled_goes_to_the_oldest_first(job):
    db, pid, eng = job["db"], job["pid"], job["eng"]
    sale(job, pid, "2026-02-10", 200000)
    paid(db, pid, JAN, commission_date=D(2026, 2, 5))
    paid(db, pid, FEB, commission_date=D(2026, 3, 5))
    pay(db, eng, 16000)
    r = run(db)
    assert [(x["settled"], x["full"]) for x in r["rows"]] == [(15000, True), (1000, False)] and r["settled"] == 16000
    assert [x["settled"] for x in run(db, MAR)["rows"]] == [1000]           # اللي قبل الفترة بياخد نصيبه الأول
    same_as_payments(db, eng)
    pay(db, eng, 50000)                                                     # دفع زيادة عن المستحق
    assert [(x["settled"], x["full"]) for x in run(db)["rows"]] == [(15000, True), (6000, True)]
    same_as_payments(db, eng)


def test_opening_balance_is_settled_before_the_commissions(job):
    db, eng = job["db"], job["eng"]
    SalesEngineerService(db).save_engineer(eng, {"name_ar": "أحمد علي", "opening_amount": 5000, "opening_date": D(2026, 1, 1)})
    paid(db, job["pid"], JAN)
    pay(db, eng, 7000)
    assert [x["settled"] for x in run(db)["rows"]] == [2000]
    same_as_payments(db, eng)


def test_deductions_and_two_engineers_settle_apart(moved):
    db, old, new = moved["db"], moved["eng"], moved["new"]
    pay(db, new, 500)
    pay(db, old, 3000)
    assert brief(run(db)) == [("EC-2026-00001", old, 15000, 4500), ("EC-2026-00002", new, 4000, 500), ("EC-2026-00002", old, -1500, None)]
    same_as_payments(db, old, new)


# ---- المطابقة مع الربحية ----------------------------------------------------------------------------
def profit_item(db, period=YEAR, code=""):
    return ProjectProfitabilityService(db).report(*period, keyword=code)["commission"]


def test_total_equals_the_profitability_item(moved):
    db, pid = moved["db"], moved["pid"]
    other = order(moved, "B-2", moved["eng"], percent=5)
    sale(moved, other, "2026-01-10", 10000)
    paid(db, other, JAN, commission_date=D(2026, 3, 9))
    for period in (YEAR, FEB, MAR, JAN):
        r = run(db, period)
        assert r["value"] == profit_item(db, period) == r["profit_item"] and r["manual"] == 0, period
    assert run(db, project_id=other)["profit_item"] == profit_item(db, code="B-2") == 500
    manual(moved, pid, 700)                                                 # يدوي على 5302: في الربحية بس
    manual(moved, None, 900)                                                # من غير أمر: ولا هنا ولا هناك
    r = run(db)
    assert (r["manual"], r["profit_item"]) == (700, profit_item(db)) and r["value"] + r["manual"] == r["profit_item"]
    one_engineer = run(db, engineer_id=moved["new"])                        # الربحية بمهندس الأمر دلوقتي ← مفيش مقارنة
    assert one_engineer["profit_item"] is None and one_engineer["manual"] is None


# ---- التفاصيل والاختيارات والصلاحيات ------------------------------------------------------------------
def test_detail_explains_the_row(moved):
    db, svc = moved["db"], reports(moved["db"])
    first, new, old = run(db)["rows"]
    text = " ".join(svc.detail(first)).replace("⁦", "").replace("⁩", "")
    assert "500,000.00" in text and "380,000.00" in text and "3% من" in text and "15,000.00" in text and "1,500.00" in text
    assert "خصم" not in " ".join(svc.detail(new))                          # فرق القديم مش بتاعه
    text = " ".join(svc.detail(old))
    assert "خصم 1,500.00" in text and "EC-2026-00001" in text and "الإيراد" not in text


def test_choices(moved):
    db, svc = moved["db"], reports(moved["db"])
    idle = engineer(db, "من غير حركات")
    order(moved, "B-9", idle)
    assert [e["id"] for e in svc.engineers()] == [moved["eng"], moved["new"]]
    assert svc.engineers(idle)[0]["id"] == idle                             # المختار بيفضل حتى لو مالوش حركات
    assert [o["code"] for o in svc.orders()] == ["A-1"]
    assert svc.orders(moved["pid"])[0]["name"] == "أمر وهمي"


def test_default_period_and_bad_input(job):
    svc = reports(job["db"])
    assert svc.default_period(dt.date(2027, 1, 9)) == (D(2026, 12, 1), D(2027, 1, 31))
    for bad in ((None, D(2026, 1, 1)), (D(2026, 2, 1), D(2026, 1, 1))):
        with pytest.raises(BusinessError, match="تاريخ البداية"):
            svc.report(*bad)
    with pytest.raises(BusinessError, match="مهندس"):
        svc.report(*YEAR, engineer_id=99999)
    with pytest.raises(BusinessError, match="أمر التوريد"):
        svc.report(*YEAR, project_id=99999)


def test_own_permission(job):
    target = reg.find_target("rep", "engineer_commissions_report")
    assert target.name_ar == "تقرير صرف نسب مهندسين المبيعات" and target.actions == ("view", "export")
    svc = reports(job["db"])
    SESSION.start({"id": 1, "username": "x", "is_admin": False}, {"rep.project_profitability.view", "sales.engineer_commissions.view"})
    try:
        for action in (lambda: svc.report(*YEAR), svc.engineers, svc.orders, lambda: svc.require_access()):
            with pytest.raises(PermissionDenied):
                action()
        SESSION.start({"id": 1, "username": "x", "is_admin": False}, {"rep.engineer_commissions_report.view"})
        assert svc.report(*YEAR)["value"] == M(0)
        with pytest.raises(PermissionDenied):
            svc.require_access(export=True)
    finally:
        SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())
