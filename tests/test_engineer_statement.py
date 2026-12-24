"""«كشف حساب مهندسي المبيعات» (12ب، المرحلة 11): الأرصدة = كروت المهندسين = دفتر الأستاذ، والخصم جوه «المستحق»، والرصيد
الافتتاحي في رصيد أول المدة، وكلام السطور بالفصحى."""
from __future__ import annotations

import pytest

from app.security.session import SESSION
from app.services import permission_registry as reg
from app.services.errors import BusinessError, PermissionDenied
from app.services.sales_engineer_service import SalesEngineerService
from tests.test_engineer_commission_posting import paid as commission
from tests.test_engineer_commissions import D, JAN, env, job, one, order, qapp, sale  # noqa: F401
from tests.test_engineer_commissions_report import moved  # noqa: F401
from tests.test_engineer_payments import bank, pay
from tests.test_engineer_statements import move
from tests.test_sales_engineers import engineer

YEAR = D(2026, 1, 1), D(2026, 12, 31)


def statements(db):
    from app.services.engineer_statement_service import EngineerStatementService
    return EngineerStatementService(db)


def run(db, period=YEAR, engineer_id=None):
    return statements(db).report(*period, engineer_id=engineer_id)


def brief(result):
    return [(r["number"], r["engineer_id"], r["kind"], r["due"], r["paid"], r["balance"]) for r in result["rows"]]


def text(key, row, **extra):
    from app.services.engineer_statement_service import cell_text
    return cell_text(key, row, **extra)


def opening(db, name, amount, side="cr", day=D(2026, 1, 1)):
    return SalesEngineerService(db).save_engineer(None, {"name_ar": name, "phone": "0100", "address": "", "opening_amount": str(amount),
                                                         "opening_side": side, "opening_date": day})


def payable(db):
    return one(db, "SELECT a.code FROM acc.accounts a JOIN acc.default_accounts d ON d.account_id = a.id WHERE d.key = 'eng_payable'")


def entry(db, day, note, lines):
    """قيد يدوي: السطر (كود الحساب، مدين، دائن، {الأعمدة الزيادة})."""
    move(db, day, note, [(one(db, "SELECT id FROM acc.accounts WHERE code = %s", code), dr, cr, rest[0] if rest else {})
                         for code, dr, cr, *rest in lines])


@pytest.fixture()
def books(moved):  # noqa: F811
    """أحمد: نسبة 15,000 في 5 فبراير وخصم 1,500 في 5 مارس، ودفعتين 6,000 خزنة و2,000 بنك. محمد: نسبة 4,000 في 5 مارس."""
    db, eng = moved["db"], moved["eng"]
    pay(db, eng, 6000, payment_date=D(2026, 2, 20), description="دفعة أولى")
    pay(db, eng, 2000, payment_date=D(2026, 3, 10), source_kind="bank", source_id=bank(db), reference_no="تحويل 44")
    return moved


# ---- السطور والأرصدة --------------------------------------------------------------------------------
def test_everyone_with_the_running_balance(books):
    old, new = books["eng"], books["new"]
    r = run(books["db"])
    assert brief(r) == [
        ("EC-2026-00001", old, "commission", 15000, 0, 15000), ("EP-2026-00001", old, "cash", 0, 6000, 9000),
        ("EC-2026-00002", new, "commission", 4000, 0, 13000), ("EC-2026-00002", old, "deduction", -1500, 0, 11500),
        ("EP-2026-00002", old, "bank", 0, 2000, 9500)]
    assert [x["own_balance"] for x in r["rows"]] == [15000, 9000, 4000, 7500, 5500]           # رصيد المهندس نفسه في «الكل»
    assert (r["opening"], r["due"], r["deducted"], r["paid"], r["payments"], r["balance"]) == (0, 17500, 1500, 8000, 2, 9500)
    assert (r["engineers"], r["engineer"]) == (2, None)


def test_one_engineer(books):
    r = run(books["db"], engineer_id=books["eng"])
    assert [x["balance"] for x in r["rows"]] == [15000, 9000, 7500, 5500]
    assert (r["due"], r["deducted"], r["paid"], r["balance"], r["ledger"]) == (13500, 1500, 8000, 5500, 5500)
    assert (r["engineer"]["name_ar"], r["orders"]) == ("أحمد علي", 1)


def test_period_starts_from_what_came_before(books):
    r = run(books["db"], (D(2026, 3, 1), D(2026, 3, 31)), books["eng"])
    assert (r["opening"], r["due"], r["paid"], r["balance"]) == (9000, -1500, 2000, 5500)
    assert [x["balance"] for x in r["rows"]] == [7500, 5500]
    r = run(books["db"], (D(2026, 1, 1), D(2026, 2, 10)))                                     # اللي بعد الفترة برّه
    assert (r["balance"], len(r["rows"]), r["ledger"]) == (15000, 1, 15000)


def test_balances_equal_the_engineers_screen_and_the_ledger(books):
    db = books["db"]
    opening(db, "له رصيد", 700)
    opening(db, "عليه رصيد", 300, "dr")
    entry(db, "2026-04-01", "تسوية", [(payable(db), 50, 0, {"engineer_id": books["new"]}), ("110101", 0, 50)])
    team = SalesEngineerService(db).overview()["rows"]
    for e in team:
        r = run(db, engineer_id=e["id"])
        assert (r["opening"] + r["due"], r["paid"], r["balance"], r["ledger"]) == (e["due"], e["paid"], e["left"], e["left"]), e["name_ar"]
    whole = run(db)
    assert whole["balance"] == whole["ledger"] == sum(e["left"] for e in team)


def test_draft_and_cancelled_documents_are_out(books):
    db = books["db"]
    before = brief(run(db))
    from tests.test_engineer_payments import draft as unpaid
    from tests.test_engineer_payments import service as payments
    unpaid(db, books["eng"], 100)
    pid = pay(db, books["eng"], 200)
    payments(db).unpost(pid)
    assert brief(run(db)) == before


# ---- الرصيد الافتتاحي ----------------------------------------------------------------------------------
@pytest.mark.parametrize("side, sign", [("cr", 1), ("dr", -1)])
def test_opening_entry_inside_the_period_is_in_the_opening_balance(env, side, sign):  # noqa: F811
    db = env["db"]
    e = opening(db, "صاحب رصيد", 700, side, D(2026, 3, 15))
    r = run(db, engineer_id=e)
    assert (r["opening"], r["opening_inside"], r["due"], r["rows"], r["balance"], r["ledger"]) == (700 * sign, True, 0, [], 700 * sign, 700 * sign)
    before = run(db, (D(2026, 1, 1), D(2026, 3, 14)), e)
    assert (before["opening"], before["balance"], before["opening_inside"]) == (0, 0, False)
    after = run(db, (D(2026, 4, 1), D(2026, 4, 30)), e)
    assert (after["opening"], after["opening_inside"]) == (700 * sign, False)


# ---- القيد اليدوي ---------------------------------------------------------------------------------------
def test_manual_entries_count_like_the_engineers_screen(books):
    db, e = books["db"], books["new"]
    entry(db, "2026-04-01", "مكافأة", [("5301", 80, 0, {"cost_center_id": books["cc_b"]}), (payable(db), 0, 80, {"engineer_id": e})])
    entry(db, "2026-04-02", "تسوية", [(payable(db), 30, 0, {"engineer_id": e}), ("110101", 0, 30)])
    r = run(db, engineer_id=e)
    assert [(x["kind"], x["due"], x["paid"]) for x in r["rows"][1:]] == [("manual", 80, 0), ("manual", 0, 30)]
    assert text("kind", r["rows"][1]) == "قيد يدوي" and text("description", r["rows"][1]) == "مكافأة"
    assert r["payments"] == 1


# ---- الملخص والكلام -------------------------------------------------------------------------------------
def test_summary_by_kind(books):
    db = books["db"]
    assert [(s["title"], s["count"], s["value"]) for s in run(db)["summary"]] == [
        ("نسب أوامر التوريد", 2, 19000), ("خصومات النسب", 1, -1500), ("سداد نقدي", 1, 6000), ("سداد بنكي", 1, 2000)]
    entry(db, "2026-04-02", "تسوية", [(payable(db), 30, 0, {"engineer_id": books["new"]}), ("110101", 0, 30)])
    r = run(db)
    assert [(s["title"], s["count"], s["value"]) for s in r["summary"][4:]] == [("قيود يدوية (المسدد)", 1, 30)]


def test_cells_are_in_formal_arabic(books):
    first, cash, _new, cut, transfer = run(books["db"])["rows"]
    keys = ("entry_date", "engineer", "kind", "number", "due", "paid", "balance")
    assert [text(k, first) for k in keys] == ["05/02/2026", "أحمد علي", "نسبة أمر توريد", "EC-2026-00001", "15,000.00", "—", "15,000.00"]
    assert text("description", first) == "A-1 — أمر وهمي\n3% من الإيراد • 01/01/2026 إلى 31/01/2026"
    assert [text(k, cut) for k in ("kind", "description", "due")] == ["خصم", "A-1 — أمر وهمي\nفرق سابق عن الحركة EC-2026-00001", "-1,500.00"]
    assert [text(k, cash) for k in ("kind", "description", "due", "paid")] == [
        "سداد نقدي", "دفعة من «الخزينة الرئيسية»\nدفعة أولى", "—", "6,000.00"]
    assert text("kind", transfer) == "سداد بنكي" and text("description", transfer).endswith("\nتحويل 44")


def test_own_difference_is_written_under_its_order(job):  # noqa: F811
    db, pid = job["db"], job["pid"]
    commission(db, pid, JAN, commission_date=D(2026, 2, 5))
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 200000)
    commission(db, pid, (D(2026, 2, 1), D(2026, 2, 28)), commission_date=D(2026, 3, 5))
    row = run(db)["rows"][1]
    assert (row["due"], row["adjustment"]) == (4500, -1500)
    assert text("description", row).endswith("• فرق سابق -1,500.00")


def test_owing_engineer_is_marked(job):  # noqa: F811
    commission(job["db"], job["pid"], JAN, commission_date=D(2026, 2, 5))
    pay(job["db"], job["eng"], 16000, payment_date=D(2026, 2, 6))
    row = run(job["db"])["rows"][-1]
    assert row["balance"] == -1000 and text("balance", row) == "1,000.00 عليه"


# ---- التفاصيل --------------------------------------------------------------------------------------------
def test_details_explain_each_movement(books):
    s = statements(books["db"])
    first, cash, new, cut, _bank = run(books["db"])["rows"]
    assert s.detail(first) == ["النسبة: 500,000.00 × 3% من الإيراد = 15,000.00، عن الفترة من 01/01/2026 إلى 31/01/2026.",
                               "رصيد «أحمد علي» بعد الحركة: 15,000.00"]
    assert s.detail(cash) == ["تم سداد 6,000.00 من «الخزينة الرئيسية».", "دفعة أولى", "رصيد «أحمد علي» بعد الحركة: 9,000.00"]
    assert s.detail(cut) == [
        "فرق الحركة EC-2026-00001: كانت نسبتها 15,000.00 وأصبحت 13,500.00 بعد حركات سُجّلت بتاريخها، فخُصم 1,500.00.",
        "سُجّل الفرق على «أحمد علي» لأن الفترة السابقة تخصّه، رغم انتقال الأمر إلى مهندس آخر.",
        "رصيد «أحمد علي» بعد الحركة: 7,500.00"]
    assert not any("أحمد" in line for line in s.detail(new))                                   # فرق غيره مايبانش عنده


def test_details_of_a_losing_order(env):  # noqa: F811
    """الخسران من غير فرق مالوش قيد أصلاً، فمايظهرش في الكشف."""
    from tests.test_engineer_commissions import cost
    db, e = env["db"], engineer(env["db"], "أحمد علي")
    pid = order(env, eng=e, percent=8, basis="profit")
    sale(env, pid, "2026-01-10", 1000)
    cost(env, pid, "2026-01-10", 1500)
    commission(db, pid, JAN)
    assert run(db)["rows"] == []


# ---- الفلاتر والصلاحيات ------------------------------------------------------------------------------------
def test_engineer_choices_have_phone_and_balance(books):
    s = statements(books["db"])
    rows = s.engineers()
    assert [(r["code"], r["name_ar"], r["left"]) for r in rows] == [("ENG-001", "أحمد علي", 5500), ("ENG-002", "محمد سعيد", 4000)]
    assert "phone" in rows[0] and [r["id"] for r in s.engineers(books["new"])] == [books["new"]]


def test_bad_filters(books):
    with pytest.raises(BusinessError, match="تاريخ البداية"):
        run(books["db"], (D(2026, 2, 1), D(2026, 1, 1)))
    with pytest.raises(BusinessError, match="غير موجود"):
        run(books["db"], engineer_id=999999)


def test_permission_is_its_own(books):
    target = reg.find_target("rep", "engineer_statement")
    assert (target.name_ar, target.action_codes()) == ("كشف حساب مهندسي المبيعات", ("view", "export"))
    s = statements(books["db"])
    try:
        SESSION.start({"id": 1, "username": "x", "is_admin": False}, {"rep.engineer_commissions_report.view"})
        for call in (lambda: s.report(*YEAR), s.engineers, lambda: s.detail({})):
            with pytest.raises(PermissionDenied):
                call()
        SESSION.start({"id": 1, "username": "x", "is_admin": False}, {"rep.engineer_statement.view"})
        assert s.report(*YEAR)["rows"]
        with pytest.raises(PermissionDenied):
            s.require_access(export=True)
    finally:
        SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())




def test_bug03_existing_view_policy_for_commission_base(env):
    """Existing statement view permission includes the commission basis."""
    from tests.test_engineer_commissions import cost
    db, e = env["db"], engineer(env["db"], "اختبار التفويض")
    pid = order(env, eng=e, percent=8, basis="profit")
    sale(env, pid, "2026-01-10", 1000)
    cost(env, pid, "2026-01-10", 250)
    commission(db, pid, JAN)
    service = statements(db)
    try:
        SESSION.start({"id": 1, "username": "limited"}, {"rep.engineer_statement.view"})
        assert not SESSION.can("rep.project_profitability.view")
        assert not SESSION.can("sales.sales_invoices.show_cost")
        row, = service.report(*YEAR)["rows"]
        assert row["profit"] == 750 and row["period_amount"] == 60
        assert "750.00" in service.detail(row)[0]
        with pytest.raises(PermissionDenied):
            service.require_access(export=True)
        SESSION.reload_permissions({"rep.project_profitability.view"})
        with pytest.raises(PermissionDenied):
            service.detail(row)
    finally:
        SESSION.start({"id": 1, "username": "admin", "is_admin": True}, set())
