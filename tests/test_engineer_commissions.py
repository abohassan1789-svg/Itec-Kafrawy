"""حساب نسبة مهندس المبيعات (12ب، المرحلة 6 — 0077): الأرقام من تقرير الربحية · الفترة ماتتكررش (حتى بجهازين) · فروق
الفترات السابقة · الخسران بصفر · السالب بيتخصم بتوضيح · المقفول والملغي. الترحيل هنا مساعد اختبار (شاشته في المرحلة 7)."""
from __future__ import annotations

import datetime as dt
import shutil
from decimal import Decimal as M

import psycopg
import pytest

from app.database import migrator
from app.security.session import SESSION
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied
from app.services.posting_service import PostingLine, PostingService
from app.services.project_profitability_service import ProjectProfitabilityService
from app.services.sales_engineer_service import SalesEngineerService
from app.services.year_closing_service import YearClosingService
from tests.test_customer_receipt_allocations import D1, D2, D3, env as trade, sell  # noqa: F401
from tests.test_income_statement import entry, env, one, qapp  # noqa: F401
from tests.test_project_engineer import device2, while_open  # noqa: F401
from tests.test_sales_engineers import engineer

DOC = "engineer_commission"
D = dt.date
JAN, FEB, MAR = ((D(2026, m, 1), D(2026, m, last)) for m, last in ((1, 31), (2, 28), (3, 31)))


def service(db):
    from app.services.engineer_commission_service import EngineerCommissionService
    return EngineerCommissionService(db)


def order(env, code="A-1", eng=None, percent=3, basis="revenue", status="open"):
    db = env["db"]
    return one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code, engineer_id, commission_percent, "
                   "commission_basis, status) VALUES (%s, 'أمر وهمي', %s, 'EGP', %s, %s, %s, %s) RETURNING id",
               code, env["cc_b"], eng, percent if eng else 0, basis, status)


def sale(env, pid, day, amount):
    dim = {"prj": pid, "cc": env["cc_b"]}
    if amount < 0:
        return entry(env["db"], day, "مرتجع", [("42", -amount, 0, dim), ("110101", 0, -amount)])
    return entry(env["db"], day, "بيع", [("110101", amount, 0), ("4101", 0, amount, dim)])


def cost(env, pid, day, amount):
    return entry(env["db"], day, "تكلفة", [("51", amount, 0, {"prj": pid, "cc": env["cc_b"]}), ("110101", 0, amount)])


def draft(db, pid, period, **extra):
    return service(db).save_draft(None, {"project_id": pid, "date_from": period[0], "date_to": period[1],
                                         "commission_date": D(2026, 6, 30), **extra})


def post(db, cid):
    """ترحيل الحركة بقيدها زي ما المرحلة 7 هتعمل: الحالة (بالرقم) والقيد في نفس الـ transaction."""
    row = service(db).get_commission(cid)
    with db.atomic() as tx:
        tx.execute("UPDATE sales.engineer_commissions SET status = 'posted' WHERE id = %s", [cid])
        no = tx.fetch_value("SELECT commission_no FROM sales.engineer_commissions WHERE id = %s", [cid])
        lines = []
        for s in row["shares"]:
            lines += [PostingLine("commission", s["amount"], description=s["name"]),
                      PostingLine("payable", s["amount"], party=("engineer", s["engineer_id"]))]
        if any(s["amount"] for s in row["shares"]):
            center = tx.fetch_value("SELECT cost_center_id FROM acc.projects WHERE id = %s", [row["project_id"]])
            PostingService(db).post_document(tx, doc_type=DOC, source_id=cid, source_no=no, entry_date=row["commission_date"],
                                             description="نسبة مهندس", lines=lines, project_id=row["project_id"],
                                             cost_center_id=center)
    return no


def unpost(db, cid):
    with db.atomic() as tx:
        PostingService(db).unpost_document(tx, doc_type=DOC, source_id=cid)
        tx.execute("UPDATE sales.engineer_commissions SET status = 'draft' WHERE id = %s", [cid])


def paid(db, pid, period):
    cid = draft(db, pid, period)
    post(db, cid)
    return cid


def raw(ex, pid, eng, start, end, **extra):
    """حركة بالـ SQL على طول (3% على 100 إيراد)."""
    data = {"project_id": pid, "engineer_id": eng, "date_from": start, "date_to": end, "commission_date": D(2026, 6, 30),
            "basis": "revenue", "percent": 3, "revenue": 100, "cost": 0, "profit": 100, "period_amount": 3, "total_amount": 3,
            **extra}
    return ex.fetch_value(f"INSERT INTO sales.engineer_commissions ({', '.join(data)}) VALUES "
                          f"({', '.join(['%s'] * len(data))}) RETURNING id", list(data.values()))


@pytest.fixture()
def job(env):
    """أمر على «أحمد» بنسبة 3% من الإيرادات، ومبيعات يناير 500,000 وتكلفتها 380,000 (مثال الخطة)."""
    db = env["db"]
    env["eng"] = engineer(db, "أحمد علي")
    env["pid"] = order(env, eng=env["eng"])
    sale(env, env["pid"], "2026-01-10", 500000)
    cost(env, env["pid"], "2026-01-10", 380000)
    return env


# ---- القاعدة ---------------------------------------------------------------------------------
def test_database_checks_the_figures(job):
    db, pid, e = job["db"], job["pid"], job["eng"]
    for bad in (dict(period_amount=4, total_amount=4), dict(total_amount=5), dict(profit=90), dict(basis="x"),
                dict(date_from=D(2026, 2, 1), date_to=D(2026, 1, 1)), dict(status="x")):
        with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.RaiseException, psycopg.errors.DataException)):
            raw(db, pid, e, **{"start": JAN[0], "end": JAN[1], **bad} if "date_from" not in bad else
                dict(start=bad["date_from"], end=bad["date_to"]))
    with pytest.raises(psycopg.errors.RaiseException, match="النسبة"):                     # لازم نسبة الأمر نفسها
        raw(db, pid, e, *JAN, percent=5, period_amount=5, total_amount=5)
    other = engineer(db, "محمد سعيد")
    with pytest.raises(psycopg.errors.RaiseException, match="مهندس"):
        raw(db, pid, other, *JAN)
    assert raw(db, pid, e, *JAN)


def test_database_refuses_overlapping_periods(job):
    db, pid, e = job["db"], job["pid"], job["eng"]
    raw(db, pid, e, *JAN)
    for start, end in (JAN, (D(2026, 1, 31), D(2026, 2, 5)), (D(2025, 12, 1), D(2026, 1, 1)), (D(2026, 1, 9), D(2026, 1, 9)),
                       (D(2025, 1, 1), D(2026, 12, 31))):
        with pytest.raises(psycopg.errors.ExclusionViolation):
            raw(db, pid, e, start, end)
    assert raw(db, pid, e, *FEB)                                                           # اليوم اللي بعده على طول
    assert raw(db, order(job, "A-2", e), e, *JAN)                                          # أمر تاني


def test_two_devices_insert_the_same_period_at_the_same_moment(job, device2):
    db, pid, e = job["db"], job["pid"], job["eng"]
    error = while_open(db, lambda tx: raw(tx, pid, e, *JAN), lambda: raw(device2, pid, e, D(2026, 1, 20), D(2026, 2, 5)))
    assert isinstance(error, psycopg.errors.ExclusionViolation)
    assert one(db, "SELECT count(*) FROM sales.engineer_commissions") == 1


def test_life_cycle(job):
    db, pid = job["db"], job["pid"]
    status = lambda cid: one(db, "SELECT status FROM sales.engineer_commissions WHERE id = %s", cid)  # noqa: E731
    cid = draft(db, pid, JAN)
    assert post(db, cid) == "EC-2026-00001"
    for sql in ("UPDATE sales.engineer_commissions SET notes = 'x' WHERE id = %s", "DELETE FROM sales.engineer_commissions WHERE id = %s"):
        with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
            db.execute(sql, [cid])
    unpost(db, cid)
    with pytest.raises(psycopg.errors.RaiseException, match="رقم رسمي"):
        db.execute("DELETE FROM sales.engineer_commissions WHERE id = %s", [cid])
    with pytest.raises(BusinessError, match="EC-2026-00001"):                              # بعد إلغاء الترحيل لسه حاجزة
        draft(db, pid, JAN)
    db.execute("UPDATE sales.engineer_commissions SET status = 'cancelled' WHERE id = %s", [cid])
    assert draft(db, pid, JAN)                                                             # الملغية بتفضّي الفترة
    with pytest.raises(psycopg.errors.RaiseException, match="ملغية"):
        db.execute("UPDATE sales.engineer_commissions SET status = 'draft' WHERE id = %s", [cid])
    assert status(cid) == "cancelled"
    fresh = draft(db, pid, FEB)
    with pytest.raises(psycopg.errors.RaiseException, match="امسحها"):                     # من غير رقم ← بتتمسح مش بتتلغي
        db.execute("UPDATE sales.engineer_commissions SET status = 'cancelled' WHERE id = %s", [fresh])
    db.execute("DELETE FROM sales.engineer_commissions WHERE id = %s", [fresh])


def test_posted_needs_its_exact_entry(job):
    db = job["db"]
    cid = draft(db, job["pid"], JAN)
    with pytest.raises(psycopg.errors.RaiseException, match="من غير قيد"):
        db.execute("UPDATE sales.engineer_commissions SET status = 'posted' WHERE id = %s", [cid])
    with pytest.raises(psycopg.errors.RaiseException, match="قيد"):
        with db.atomic() as tx:
            tx.execute("UPDATE sales.engineer_commissions SET status = 'posted' WHERE id = %s", [cid])
            PostingService(db).post_document(tx, doc_type=DOC, source_id=cid, source_no="x", entry_date=D(2026, 6, 30),
                                             description="x", project_id=job["pid"], cost_center_id=job["cc_b"], lines=[
                                                 PostingLine("commission", 1), PostingLine("payable", 1, party=("engineer", job["eng"]))])
    post(db, cid)
    with pytest.raises(psycopg.errors.RaiseException, match="قيد"):                        # إلغاء الترحيل لازم يمسح القيد
        db.execute("UPDATE sales.engineer_commissions SET status = 'draft' WHERE id = %s", [cid])


def test_closed_order_takes_only_the_commission_entry(job):
    db, pid = job["db"], job["pid"]
    db.execute("UPDATE acc.projects SET status = 'closed' WHERE id = %s", [pid])
    cid = paid(db, pid, JAN)
    assert one(db, "SELECT sum(l.debit) FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id "
                   "WHERE j.source_type = %s AND j.source_id = %s AND l.project_id = %s", DOC, cid, pid) == 15000
    with pytest.raises(psycopg.errors.RaiseException, match="مش جاري"):
        sale(job, pid, "2026-02-01", 10)
    late = draft(db, pid, FEB)
    db.execute("UPDATE acc.projects SET status = 'cancelled' WHERE id = %s", [pid])
    with pytest.raises(psycopg.errors.RaiseException, match="ملغي"):
        post(db, late)


def test_draft_blocks_closing_its_year(job):
    db = job["db"]
    draft(db, job["pid"], JAN, commission_date=D(2025, 12, 31))
    with pytest.raises(BusinessError, match="صرف نسبة مهندس"):
        YearClosingService(db).close_year(one(db, "SELECT id FROM core.fiscal_years WHERE year_code = '2025'"))
    with pytest.raises(psycopg.errors.RaiseException, match="ونسب مهندسين"):                # ولا مدتها تتغيّر من تحتها
        db.execute("UPDATE core.fiscal_years SET end_date = '2025-12-30' WHERE year_code = '2025'")


@pytest.mark.empty_db               # سكريبتات جزئية ← محتاج قاعدة فاضية خالص
def test_upgrade_with_data(temp_db, tmp_path):
    db, old = temp_db, tmp_path / "migrations"
    old.mkdir()
    for f in migrator.migrations_dir().glob("*.sql"):
        if int(f.name[:4]) <= 76:
            shutil.copy(f, old / f.name)
    migrator.migrate(db, old)
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES ('2026', '2026-01-01', '2026-12-31')")
    env = {"db": db, "cc_b": one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")}
    e = engineer(db, "أحمد علي")
    pid = order(env, eng=e)
    sale(env, pid, "2026-01-10", 1000)
    db.execute("UPDATE acc.projects SET status = 'closed' WHERE id = %s", [pid])
    tables = ("acc.projects", "acc.journal_entries", "acc.journal_lines", "party.sales_engineers", "acc.default_accounts")
    before = [db.fetch_all(f"SELECT * FROM {t} ORDER BY 1") for t in tables]
    migrator.migrate(db)
    assert [db.fetch_all(f"SELECT * FROM {t} ORDER BY 1") for t in tables] == before
    assert raw(db, pid, e, *JAN)


def test_every_foreign_key_has_an_index(env):
    missing = env["db"].fetch_all("""
        SELECT c.conrelid::regclass::text AS t, a.attname FROM pg_constraint c
          JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
         WHERE c.contype = 'f' AND c.conrelid::regclass::text LIKE 'sales.engineer_commission%%'
           AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1])""")
    assert missing == [] and one(env["db"], "SELECT to_regclass('sales.engineer_commissions') IS NOT NULL")


# ---- الحساب -----------------------------------------------------------------------------------
def test_plan_example(job):
    """مثال الخطة: 500,000 إيراد و120,000 ربح ← 3% = 15,000 · 10% من صافي الربح = 12,000."""
    db, pid = job["db"], job["pid"]
    r = service(db).calculate(pid, *JAN)
    assert (r["revenue"], r["cost"], r["profit"], r["period_amount"], r["total_amount"]) == (500000, 380000, 120000, 15000, 15000)
    assert (r["engineer_id"], r["engineer_name"], r["percent"], r["basis"], r["adjustments"]) == (job["eng"], "أحمد علي", 3, "revenue", [])
    db.execute("UPDATE acc.projects SET commission_percent = 10, commission_basis = 'profit' WHERE id = %s", [pid])
    assert service(db).calculate(pid, *JAN)["period_amount"] == 12000


def test_figures_equal_the_profitability_report(trade):
    db = trade["db"]
    e = engineer(db)
    pid = one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code, customer_id, engineer_id, commission_percent, "
                  "commission_basis) VALUES ('A-9', 'أمر وهمي', (SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active "
                  "ORDER BY code LIMIT 1), 'EGP', %s, %s, 2.75, 'profit') RETURNING id", trade["cust"], e)
    _, sold = sell(trade, [(trade["item"], "10", "150.33")], d=D2, project_id=pid, discount_amount="100")
    trade["ret"].save_draft(None, dict(return_date=D3, warehouse_id=trade["main"], project_id=pid, currency_code="EGP",
                                       customer_id=trade["cust"], lines=[dict(source_line_id=sold[0]["id"], qty="3")]), post=True)
    report = ProjectProfitabilityService(db)
    for period in ((D1, D3), (D2, D2), (D3, D3)):
        row = next(r for r in report.report(*period)["rows"] if r["id"] == pid)
        r = service(db).calculate(pid, *period)
        assert (r["revenue"], r["cost"], r["profit"]) == (row["revenue"], row["cost"], row["profit"])
        assert r["period_amount"] == max(M(0), (row["profit"] * M("0.0275")).quantize(M("0.01"), "ROUND_HALF_UP"))


def test_commission_entry_does_not_change_its_own_base(job):
    db, pid = job["db"], job["pid"]
    db.execute("UPDATE acc.projects SET commission_percent = 10, commission_basis = 'profit' WHERE id = %s", [pid])
    cid = draft(db, pid, JAN, commission_date=JAN[1])                  # قيد النسبة نفسه جوه الفترة
    post(db, cid)
    assert next(r for r in ProjectProfitabilityService(db).report(*JAN)["rows"] if r["id"] == pid)["profit"] == 108000
    assert service(db).calculate(pid, *JAN, commission_id=cid)["profit"] == 120000
    assert service(db).calculate(pid, *FEB)["adjustments"] == []


def test_losing_period_is_zero_and_still_reserves(job):
    """الخسران بصفر وبيترحّل من غير قيد، ولو بقى كسبان بحركة متأخرة فرقه ينزل كامل."""
    db, pid = job["db"], job["pid"]
    db.execute("UPDATE acc.projects SET commission_percent = 10, commission_basis = 'profit' WHERE id = %s", [pid])
    cost(job, pid, "2026-02-05", 1000)
    r = service(db).calculate(pid, *FEB)
    assert (r["profit"], r["period_amount"], r["total_amount"]) == (-1000, 0, 0)
    assert any("خسران" in n for n in r["explanation"])
    feb = paid(db, pid, FEB)
    assert one(db, "SELECT count(*) FROM acc.journal_entries WHERE source_type = %s", DOC) == 0
    sale(job, pid, "2026-02-20", 600)                                 # لسه خسران ← مفيش فرق
    assert service(db).calculate(pid, *MAR)["adjustments"] == []
    sale(job, pid, "2026-02-21", 1400)                                # بقى كسبان 1,000
    (a,) = service(db).calculate(pid, *MAR)["adjustments"]
    assert (a["source_id"], a["previous_amount"], a["current_amount"], a["amount"]) == (feb, 0, 100, 100)
    paid(db, pid, MAR)
    cost(job, pid, "2026-02-22", 5000)                                # رجع خسران ← اللي اتصرف يترد كله
    (a,) = service(db).calculate(pid, D(2026, 4, 1), D(2026, 4, 30))["adjustments"]
    assert (a["previous_amount"], a["current_amount"], a["amount"]) == (100, 0, -100)


# ---- فروق الفترات السابقة ------------------------------------------------------------------------
def test_late_return_and_late_sale_are_settled_once(job):
    """مثال الخطة: مرتجع متأخر 50,000 ← 1,500 تتخصم من 6,000 = 4,500، وبعدها مايتحسبش تاني."""
    db, pid = job["db"], job["pid"]
    jan = paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 200000)
    r = service(db).calculate(pid, *FEB)
    (a,) = r["adjustments"]
    assert (a["source_id"], a["previous_amount"], a["current_amount"], a["amount"]) == (jan, 15000, 13500, -1500)
    assert (r["period_amount"], r["adjustment_amount"], r["total_amount"]) == (6000, -1500, 4500)
    assert any("EC-2026-00001" in n and "1,500.00" in n and "خصم" in n for n in r["explanation"])
    feb = paid(db, pid, FEB)
    assert SalesEngineerService(db).overview()["totals"]["left"] == 19500
    assert service(db).calculate(pid, *MAR)["adjustments"] == []
    sale(job, pid, "2026-01-26", 10000)                               # متأخرة بالزيادة على فترة اتعدّلت قبل كده
    (a,) = service(db).calculate(pid, *MAR)["adjustments"]
    assert (a["previous_amount"], a["current_amount"], a["amount"]) == (13500, 13800, 300)
    unpost(db, feb)                                                   # إلغاء ترحيل اللي فيها الفرق ← الفرق يرجع كامل
    (a,) = service(db).calculate(pid, *MAR)["adjustments"]
    assert (a["previous_amount"], a["current_amount"], a["amount"]) == (15000, 13800, -1200)


def test_same_difference_cannot_be_posted_twice(job):
    """مسودتين شايفين نفس الفرق: اللي بتترحّل الأول بتاخده، والتانية القاعدة بترفضها لحد ما تتحسب من جديد."""
    db, pid = job["db"], job["pid"]
    paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    feb, mar = draft(db, pid, FEB), draft(db, pid, MAR)
    assert [service(db).get_commission(c)["total_amount"] for c in (feb, mar)] == [-1500, -1500]
    post(db, feb)
    with pytest.raises(psycopg.errors.RaiseException, match="من جديد"):
        post(db, mar)
    row = service(db).get_commission(mar)
    service(db).save_draft(mar, row, row["row_version"])
    assert service(db).get_commission(mar)["adjustments"] == []
    post(db, mar)


def test_source_with_a_settled_difference_stays_posted(job):
    db, pid = job["db"], job["pid"]
    jan = paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    feb = paid(db, pid, FEB)
    with pytest.raises(psycopg.errors.RaiseException, match="EC-2026-00002"):
        unpost(db, jan)
    unpost(db, feb)
    unpost(db, jan)


def test_negative_total_goes_on_his_balance_with_a_reason(job):
    """رد المستخدم 2026-12-23: السالب بيتخصم من رصيده عادي وبتوضيح: 600 − 1,500 = −900."""
    db, pid = job["db"], job["pid"]
    paid(db, pid, JAN)
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 20000)
    r = service(db).calculate(pid, *FEB)
    assert (r["period_amount"], r["adjustment_amount"], r["total_amount"]) == (600, -1500, -900)
    assert any("900.00" in n and "رصيد" in n and "أحمد علي" in n for n in r["explanation"])
    paid(db, pid, FEB)
    totals = SalesEngineerService(db).overview()["totals"]            # خصم من المستحق مش مدفوع
    assert (totals["due"], totals["paid"], totals["left"]) == (14100, 0, 14100)


def test_returns_bigger_than_sales_in_the_period_itself(job):
    db, pid = job["db"], job["pid"]
    sale(job, pid, "2026-02-10", -50000)
    r = service(db).calculate(pid, *FEB)
    assert (r["revenue"], r["period_amount"], r["total_amount"]) == (-50000, -1500, -1500)
    assert any("المرتجعات" in n for n in r["explanation"])
    paid(db, pid, FEB)
    assert SalesEngineerService(db).overview()["totals"]["left"] == -1500


def test_new_rate_does_not_touch_paid_periods(job):
    db, pid = job["db"], job["pid"]
    paid(db, pid, JAN)
    db.execute("UPDATE acc.projects SET commission_percent = 10, commission_basis = 'profit' WHERE id = %s", [pid])
    assert service(db).calculate(pid, *FEB)["adjustments"] == []
    sale(job, pid, "2026-01-25", -50000)
    (a,) = service(db).calculate(pid, *FEB)["adjustments"]            # الفرق بنسبة الحركة القديمة وأساسها
    assert a["amount"] == -1500


def test_old_engineer_keeps_his_own_difference(job):
    """رد المستخدم 2026-12-23: الأمر اتنقل لمحمد ← فرق يناير على أحمد، ومحمد نسبته كاملة."""
    db, pid = job["db"], job["pid"]
    paid(db, pid, JAN)
    new = engineer(db, "محمد سعيد")
    db.execute("UPDATE acc.projects SET engineer_id = %s, commission_percent = 2 WHERE id = %s", [new, pid])
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 200000)
    r = service(db).calculate(pid, *FEB)
    assert (r["engineer_id"], r["period_amount"], r["adjustment_amount"], r["total_amount"]) == (new, 4000, -1500, 2500)
    assert [(s["engineer_id"], s["name"], s["amount"]) for s in r["shares"]] == [(new, "محمد سعيد", 4000), (job["eng"], "أحمد علي", -1500)]
    paid(db, pid, FEB)
    assert {r["id"]: r["left"] for r in SalesEngineerService(db).overview()["rows"]} == {job["eng"]: 13500, new: 4000}
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [job["eng"]])
    sale(job, pid, "2026-01-26", 10000)
    with pytest.raises(BusinessError, match="«أحمد علي» موقوف"):
        service(db).calculate(pid, *MAR)


# ---- الرسايل والحفظ --------------------------------------------------------------------------------
def test_clear_messages(job):
    db, e = job["db"], job["eng"]
    s = service(db)
    paid(db, job["pid"], JAN)
    draft(db, job["pid"], FEB)
    cases = [(job["pid"], JAN[1], JAN[0], "قبل النهاية"), (job["pid"], None, JAN[1], "الفترة"),
             (order(job, "B-1"), *JAN, "مالوش مهندس"), (order(job, "B-2", e, 0), *JAN, "نسبة"),
             (order(job, "B-3", e, status="cancelled"), *JAN, "ملغي"), (999999, *JAN, "مش موجود"),
             (job["pid"], D(2026, 1, 31), D(2026, 1, 31), "EC-2026-00001"), (job["pid"], *FEB, "مسودة 2")]
    for pid, start, end, text in cases:
        with pytest.raises(BusinessError, match=text):
            s.calculate(pid, start, end)
    with pytest.raises(BusinessError, match="01/01/2026"):                                 # ومعاها فترة الحركة القديمة
        s.calculate(job["pid"], *JAN)
    with pytest.raises(BusinessError, match="مهندس"):                                      # الشاشة مختارة مهندس والأمر بقى على غيره
        s.calculate(job["pid"], *MAR, engineer_id=engineer(db, "محمد سعيد"))
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [e])
    with pytest.raises(BusinessError, match="موقوف"):
        s.calculate(job["pid"], *MAR)


def test_draft_is_saved_edited_and_audited(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    cid = draft(db, pid, JAN, notes="  ملحوظة  ")
    row = s.get_commission(cid)
    assert (row["status"], row["commission_no"], row["label"], row["notes"], row["total_amount"]) == ("draft", None, "مسودة 1", "ملحوظة", 15000)
    assert s.save_draft(cid, {**row, "date_to": D(2026, 1, 5)}, row["row_version"]) == cid
    assert s.get_commission(cid)["total_amount"] == 0
    with pytest.raises(ConcurrentEditError):
        s.save_draft(cid, row, row["row_version"])
    with pytest.raises(BusinessError, match="تاريخ الحركة"):
        draft(db, pid, FEB, commission_date=None)
    with pytest.raises(BusinessError, match="سنة مالية"):
        draft(db, pid, FEB, commission_date=D(2030, 1, 1))
    post(db, cid)
    row = s.get_commission(cid)
    with pytest.raises(BusinessError, match="مرحّل"):
        s.save_draft(cid, row, row["row_version"])
    actions = db.fetch_all("SELECT action FROM sec.audit_log WHERE entity = 'sales.engineer_commissions' ORDER BY id")
    assert [a["action"] for a in actions] == ["create", "update"]


def test_two_devices_save_the_same_period(job, device2):
    """الجهاز الأول حفظ ولسه ماخلّصش ← التاني بيستنى، وبيترفض برقم الحركة اللي سبقته."""
    db, pid = job["db"], job["pid"]
    first = service(db)
    error = while_open(db, lambda tx: first._save(tx, None, {"project_id": pid, "date_from": JAN[0], "date_to": JAN[1],
                                                             "commission_date": D(2026, 6, 30), "notes": None}, None),
                       lambda: draft(device2, pid, (D(2026, 1, 15), D(2026, 2, 15))))
    assert isinstance(error, BusinessError) and "مسودة 1" in str(error)
    assert one(db, "SELECT count(*) FROM sales.engineer_commissions") == 1


def test_two_devices_changing_the_engineer_while_saving(job, device2):
    db, pid = job["db"], job["pid"]
    new = engineer(db, "محمد سعيد")
    error = while_open(db, lambda tx: tx.execute("UPDATE acc.projects SET engineer_id = %s WHERE id = %s", [new, pid]),
                       lambda: draft(device2, pid, JAN))
    assert isinstance(error, BusinessError) and "اتغيّر" in str(error)


def test_engineer_with_a_commission_is_not_deleted(job):
    db, pid = job["db"], job["pid"]
    draft(db, pid, JAN)
    db.execute("UPDATE acc.projects SET engineer_id = %s WHERE id = %s", [engineer(db, "محمد سعيد"), pid])
    with pytest.raises(BusinessError, match="حركات صرف"):
        SalesEngineerService(db).delete_engineer(job["eng"])


def test_permissions(job):
    db, pid = job["db"], job["pid"]
    s = service(db)
    SESSION.start({"id": 1}, {s.PERM + ".view"})
    assert s.calculate(pid, *JAN)["total_amount"] == 15000                                 # من غير صلاحية تقرير الربحية
    with pytest.raises(PermissionDenied):
        draft(db, pid, JAN)
    SESSION.start({"id": 1}, set())
    with pytest.raises(PermissionDenied):
        s.calculate(pid, *JAN)


def test_sec01_commission_preview(env, remote_reader):
    svc = service(env["db"])
    revoke = remote_reader(svc.PERM + ".view")
    row = {"shares": []}
    assert svc.preview(row) == []
    revoke()
    with pytest.raises(PermissionDenied):
        svc.preview(row)
