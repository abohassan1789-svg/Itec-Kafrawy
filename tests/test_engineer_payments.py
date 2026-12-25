"""سداد مهندسين المبيعات (12ب، المرحلة 9 — 0078): حماية القاعدة · القيد من غير أي أثر على المصروفات · التنبيهات جوه القفل ·
إلغاء الترحيل والإلغاء والمسح · جهازين في نفس اللحظة · الكشوف والكروت والربحية · منع إلغاء صرف اتسدد منه."""
from __future__ import annotations

import contextlib
import threading
from decimal import Decimal as M

import psycopg
import pytest

from app.security.session import SESSION
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied
from app.services.general_ledger_service import GeneralLedgerService
from app.services.project_profitability_service import ProjectProfitabilityService
from app.services.sales_engineer_service import SalesEngineerService
from app.services.statement_service import StatementService
from tests.helpers import raw_close_year
from tests.test_engineer_commission_posting import at_once
from tests.test_engineer_commission_posting import paid as commission
from tests.test_engineer_commissions import (  # noqa: F401
    D, FEB, JAN, device2, env, job, one, order, qapp, sale,
)
from tests.test_engineer_commissions import service as commissions
from tests.test_sales_engineers import engineer
from tests.test_income_statement import entry

DOC = "engineer_payment"
DAY = D(2026, 6, 30)


def service(db):
    from app.services.engineer_payment_service import EngineerPaymentService
    return EngineerPaymentService(db)


def treasury(db, code="TRS-001"):
    return one(db, "SELECT id FROM cash.treasuries WHERE code = %s", code)


def bank(db, code="BNK-001-01"):
    return one(db, "SELECT id FROM cash.bank_accounts WHERE code = %s", code)


def data(db, eng, amount=6000, **extra):
    return {"payment_date": DAY, "engineer_id": eng, "source_kind": "treasury", "source_id": treasury(db), "amount": amount, **extra}


def draft(db, eng, amount=6000, **extra):
    return service(db).save_payment(None, data(db, eng, amount, **extra))


def accept(db, pid):
    """موافقة المستخدم على التنبيهات اللي ظاهرة دلوقتي."""
    row = service(db).get_payment(pid)
    return service(db).figures(row, pid)


def pay(db, eng, amount=6000, **extra):
    pid = draft(db, eng, amount, **extra)
    service(db).post(pid, accepted=accept(db, pid))
    return pid


def leave(job, amount):
    """يسيب المبلغ ده بس في الخزينة الرئيسية."""
    db = job["db"]
    out = service(db).figures(data(db, None))["source_balance"] - amount
    entry(db, "2026-02-01", "سحب", [("51", out, 0, {"cc": job["cc_b"]}), ("110101", 0, out)])


def lines(db, pid):
    return [(r["code"], r["engineer_id"], r["debit"], r["credit"]) for r in db.fetch_all(
        "SELECT a.code, l.engineer_id, l.debit, l.credit FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id "
        "JOIN acc.accounts a ON a.id = l.account_id WHERE j.source_type = %s AND j.source_id = %s AND j.status = 'posted' "
        "ORDER BY l.line_no", [DOC, pid])]


def version(db, pid):
    return one(db, "SELECT row_version FROM cash.engineer_payments WHERE id = %s", pid)


def team(db, eng):
    return next({k: r[k] for k in ("due", "paid", "left")} for r in SalesEngineerService(db).overview()["rows"] if r["id"] == eng)


def raw(ex, eng, **extra):
    """سداد بالـ SQL على طول."""
    row = {"payment_date": DAY, "engineer_id": eng, "source_kind": "treasury",
           "treasury_id": ex.fetch_value("SELECT id FROM cash.treasuries WHERE code = 'TRS-001'"), "amount": 100, **extra}
    return ex.fetch_value(f"INSERT INTO cash.engineer_payments ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))}) RETURNING id",
                          list(row.values()))


@pytest.fixture()
def owed(job):
    """أحمد مستحق له 15,000 (نسبة يناير 3% من 500,000)، والخزنة فيها 120,000."""
    job["cid"] = commission(job["db"], job["pid"], JAN)
    return job


# ---- القاعدة ---------------------------------------------------------------------------------
def test_table_rules(owed):
    db, e = owed["db"], owed["eng"]
    for bad in (dict(amount=0), dict(amount=-5), dict(bank_account_id=bank(db)), dict(treasury_id=None),
                dict(source_kind="bank"), dict(reference_no=" "), dict(description=" ")):
        with pytest.raises(psycopg.errors.CheckViolation):
            raw(db, e, **bad)
    for bad, text in ((dict(status="posted"), "مسودة"), (dict(payment_no="EP-2026-00001"), "مسودة"),
                      (dict(payment_date=D(2031, 1, 1)), "سنة مالية")):
        with pytest.raises(psycopg.errors.RaiseException, match=text):
            raw(db, e, **bad)
    pid = raw(db, e)
    row = db.fetch_one("SELECT * FROM cash.engineer_payments WHERE id = %s", [pid])
    assert (row["status"], row["payment_no"], row["row_version"]) == ("draft", None, 1)
    with pytest.raises(psycopg.errors.RaiseException, match="ثابت"):
        db.execute("UPDATE cash.engineer_payments SET draft_no = 999 WHERE id = %s", [pid])
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [e])
    with pytest.raises(psycopg.errors.RaiseException, match="موقوف"):
        raw(db, e)


def test_every_foreign_key_has_an_index(owed):
    missing = owed["db"].fetch_all("""
        SELECT a.attname FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
         WHERE c.conrelid = 'cash.engineer_payments'::regclass AND c.contype = 'f'
           AND NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1])""")
    assert missing == []


def test_database_ties_the_payment_to_its_entry(owed):
    db, e = owed["db"], owed["eng"]
    pid = raw(db, e)
    with pytest.raises(psycopg.errors.RaiseException, match="من غير قيد"):
        db.execute("UPDATE cash.engineer_payments SET status = 'posted' WHERE id = %s", [pid])
    pid = pay(db, e)
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل"):
        db.execute("UPDATE cash.engineer_payments SET amount = 7 WHERE id = %s", [pid])
    with pytest.raises(psycopg.errors.RaiseException, match="وليه قيد"):
        db.execute("UPDATE cash.engineer_payments SET status = 'draft' WHERE id = %s", [pid])
    with pytest.raises(psycopg.errors.RaiseException, match="ماتتمسحش|مايتمسحش"):
        db.execute("DELETE FROM cash.engineer_payments WHERE id = %s", [pid])
    with pytest.raises(psycopg.errors.RaiseException, match="الغي ترحيله"):
        db.execute("UPDATE cash.engineer_payments SET status = 'cancelled' WHERE id = %s", [pid])


def test_drafts_stop_closing_the_year(owed):
    db, e = owed["db"], owed["eng"]
    db.execute("DELETE FROM acc.journal_entries WHERE status = 'draft'")
    draft(db, e)
    with pytest.raises(psycopg.errors.RaiseException, match="1 سند مسودة"):
        raw_close_year(db, "2026")
    from app.repositories.year_closing_repository import DRAFT_DOCS
    assert ("cash.engineer_payments", "سداد مهندس مبيعات") in DRAFT_DOCS


# ---- الترحيل وقيده --------------------------------------------------------------------------------
def test_post_pays_from_the_treasury(owed):
    db, e = owed["db"], owed["eng"]
    pid = draft(db, e, reference_no=" 77 ", description="  دفعة   أولى ")
    assert service(db).post(pid, version(db, pid)) == "EP-2026-00001"
    due = one(db, "SELECT a.code FROM acc.default_accounts d JOIN acc.accounts a ON a.id = d.account_id WHERE d.key = 'eng_payable'")
    assert lines(db, pid) == [(due, e, 6000, 0), ("110101", None, 0, 6000)]
    head = db.fetch_one("SELECT * FROM acc.journal_entries WHERE source_type = %s AND source_id = %s", [DOC, pid])
    assert (head["source_no"], head["entry_date"]) == ("EP-2026-00001", DAY)
    assert "أحمد علي" in head["description"] and "دفعة أولى" in head["description"]
    got = service(db).get_payment(pid)
    assert (got["status"], got["reference_no"], got["description"], got["posted_by_name"]) == ("posted", "77", "دفعة أولى", SESSION.username)
    assert team(db, e) == {"due": 15000, "paid": 6000, "left": 9000}
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity = 'cash.engineer_payments' AND action = 'post'") == 1


def test_post_pays_from_the_bank(owed):
    db, e = owed["db"], owed["eng"]
    pid = pay(db, e, 4000, source_kind="bank", source_id=bank(db))
    account = one(db, "SELECT a.code FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id WHERE b.id = %s", bank(db))
    assert lines(db, pid)[1] == (account, None, 0, 4000)


def test_payment_is_not_an_expense_and_leaves_the_order_alone(owed):
    db, e = owed["db"], owed["eng"]
    year = (D(2026, 1, 1), D(2026, 12, 31))
    before = ProjectProfitabilityService(db).report(*year)["rows"]
    pid = pay(db, e)
    assert ProjectProfitabilityService(db).report(*year)["rows"] == before
    assert db.fetch_all("SELECT 1 FROM acc.journal_lines l JOIN acc.journal_entries j ON j.id = l.entry_id JOIN acc.accounts a ON "
                        "a.id = l.account_id WHERE j.source_type = %s AND j.source_id = %s AND (a.account_type IN ('expense', "
                        "'revenue') OR l.project_id IS NOT NULL)", [DOC, pid]) == []
    figures = commissions(db).calculate(owed["pid"], *FEB)
    assert figures["adjustments"] == []                                                    # السداد مابيغيّرش حساب النسبة


def test_required_fields(owed):
    db, e = owed["db"], owed["eng"]
    for bad, text in ((dict(engineer_id=None), "المهندس"), (dict(source_id=None), "الخزنة"), (dict(amount=""), "المبلغ"),
                      (dict(amount="abc"), "المبلغ"), (dict(amount=0), "أكبر من صفر"), (dict(amount="1.234"), "بقرشين"),
                      (dict(payment_date=None), "تاريخ"), (dict(reference_no="x" * 41), "المرجع"),
                      (dict(description="x" * 501), "البيان"), (dict(source_kind="bank", source_id=None), "البنك")):
        with pytest.raises(BusinessError, match=text):
            service(db).save_payment(None, data(db, e, **{"amount": 10, **bad}))
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [e])
    with pytest.raises(BusinessError, match="موقوف"):
        draft(db, e)


# ---- التنبيهات --------------------------------------------------------------------------------
def test_overpaying_needs_a_yes(owed):
    from app.services.engineer_payment_service import PaymentWarnings
    db, e = owed["db"], owed["eng"]
    pid = draft(db, e, 20000)
    with pytest.raises(PaymentWarnings, match="5,000.00") as caught:
        service(db).post(pid)
    assert service(db).get_payment(pid)["status"] == "draft" and caught.value.figures["over"] == 5000
    service(db).post(pid, accepted=caught.value.figures)
    assert team(db, e) == {"due": 15000, "paid": 20000, "left": -5000}
    commission(db, owed["pid"], FEB)
    sale(owed, owed["pid"], "2026-03-05", 100000)
    commission(db, owed["pid"], (D(2026, 3, 1), D(2026, 3, 31)))                          # النسبة الجاية بتتخصم منها الزيادة
    assert team(db, e)["left"] == -2000


def test_short_treasury_is_a_warning_with_the_overdraft_counted(owed):
    from app.services.engineer_payment_service import PaymentWarnings
    db, e = owed["db"], owed["eng"]
    leave(owed, 2000)
    pid = draft(db, e, 6000)
    with pytest.raises(PaymentWarnings, match="4,000.00") as caught:                       # الخزنة فيها 2,000
        service(db).post(pid)
    assert (caught.value.figures["over"], caught.value.figures["short"]) == (0, 4000)
    service(db).post(pid, accepted=caught.value.figures)
    account = bank(db)
    db.execute("UPDATE cash.bank_accounts SET account_type = 'overdraft', overdraft_limit = 5000 WHERE id = %s", [account])
    figures = service(db).figures(data(db, e, 5000, source_kind="bank", source_id=account))
    assert (figures["short"], figures["source_after"]) == (0, figures["source_balance"] - 5000)


def test_figures_before_and_after(owed):
    db, e = owed["db"], owed["eng"]
    first = pay(db, e, 6000)
    f = service(db).figures(data(db, e, "1,000.50"))
    assert {k: f[k] for k in ("due", "paid", "payments", "left", "amount", "after")} == \
        {"due": 15000, "paid": 6000, "payments": 1, "left": 9000, "amount": M("1000.50"), "after": M("7999.50")}
    row = service(db).get_payment(first)                                                   # المرحّل: المسدد غير الدفعة دي
    f = service(db).figures(row, first)
    assert (f["paid"], f["payments"], f["left"], f["after"]) == (0, 0, 15000, 9000)
    assert f["source_after"] == f["source_balance"] - 6000 == service(db).figures(data(db, e, 0))["source_balance"]
    empty = service(db).figures({"engineer_id": None, "source_kind": "treasury", "source_id": None, "amount": "abc"})
    assert (empty["due"], empty["source_balance"], empty["amount"], empty["over"], empty["short"]) == (None, None, 0, 0, 0)
    second = draft(db, e, 500)
    assert [x["id"] for x in service(db).figures(data(db, e, 100))["drafts"]] == [second]  # مسودة تانية لنفس المهندس
    assert service(db).figures(data(db, e, 100), second)["drafts"] == []


def test_movements_show_what_was_paid_of_each(owed):
    db, pid, e = owed["db"], owed["pid"], owed["eng"]
    SalesEngineerService(db).save_engineer(e, {"name_ar": "أحمد علي", "opening_amount": 2000, "opening_date": D(2026, 1, 1)})
    sale(owed, pid, "2026-01-25", -50000)
    sale(owed, pid, "2026-02-10", 20000)
    commission(db, pid, FEB)                                                               # −900
    sale(owed, pid, "2026-03-10", 100000)
    commission(db, pid, (D(2026, 3, 1), D(2026, 3, 31)))                                   # 3,000
    pay(db, e, 5000)
    rows = service(db).movements(e, amount=M(12000))
    assert [(r["amount"], r["settled"], r["now"], r["rest"]) for r in rows] == [
        (2000, 2000, 0, 0), (15000, 3900, 11100, 0), (-900, 0, 0, 0), (3000, 0, 900, 2100)]
    assert [r["order_code"] for r in rows] == [None, "A-1", "A-1", "A-1"]
    f = service(db).figures(data(db, e, 12000))
    assert sum(r["rest"] for r in rows) == f["after"] == 2100                              # نفس رقم الكروت
    assert sum(r["amount"] for r in rows) == f["due"]


# ---- إلغاء الترحيل / الإلغاء / المسح ------------------------------------------------------------------
def test_unpost_keeps_the_number(owed):
    db, e = owed["db"], owed["eng"]
    pid = pay(db, e)
    service(db).unpost(pid, version(db, pid))
    assert lines(db, pid) == [] and team(db, e)["left"] == 15000
    row = service(db).get_payment(pid)
    assert (row["status"], row["payment_no"], row["posted_at"]) == ("draft", "EP-2026-00001", None)
    with pytest.raises(BusinessError, match="رقم"):
        service(db).delete_payment(pid)
    with pytest.raises(BusinessError, match="سنة"):
        service(db).save_payment(pid, data(db, e, payment_date=D(2025, 6, 30)))
    service(db).save_payment(pid, data(db, e, 7000))
    assert service(db).post(pid) == "EP-2026-00001"
    service(db).unpost(pid)
    service(db).cancel_payment(pid)
    assert service(db).get_payment(pid)["status"] == "cancelled"
    for action in (service(db).post, service(db).cancel_payment, service(db).delete_payment, service(db).unpost):
        with pytest.raises(BusinessError, match="ملغي"):
            action(pid)
    with pytest.raises(psycopg.errors.RaiseException, match="ملغي"):
        db.execute("UPDATE cash.engineer_payments SET amount = 1 WHERE id = %s", [pid])
    assert service(db).post(draft(db, e)) == "EP-2026-00002"


def test_draft_without_a_number_is_deleted(owed):
    db, e = owed["db"], owed["eng"]
    pid = draft(db, e)
    with pytest.raises(BusinessError, match="امسح"):
        service(db).cancel_payment(pid)
    service(db).delete_payment(pid, version(db, pid))
    assert service(db).get_payment(pid) is None
    with pytest.raises(BusinessError, match="مش موجود"):
        service(db).post(pid)


def test_save_and_post_in_one_step(owed):
    from app.services.engineer_payment_service import PaymentWarnings
    db, e = owed["db"], owed["eng"]
    with pytest.raises(PaymentWarnings):
        service(db).save_payment(None, data(db, e, 20000), post=True)
    assert one(db, "SELECT count(*) FROM cash.engineer_payments") == 0                     # مفيش حاجة اتحفظت
    pid = service(db).save_payment(None, data(db, e, 500), post=True)
    assert service(db).get_payment(pid)["payment_no"] == "EP-2026-00001"


def test_stopped_engineer_and_closed_year(owed):
    db, e = owed["db"], owed["eng"]
    posted, waiting = pay(db, e, 1000), draft(db, e, 500)
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [e])
    with pytest.raises(BusinessError, match="موقوف"):
        service(db).post(waiting)
    service(db).unpost(posted)                                                             # الرجوع مسموح
    db.execute("UPDATE party.sales_engineers SET is_active = true WHERE id = %s", [e])
    service(db).post(posted)
    service(db).delete_payment(waiting)
    db.execute("DELETE FROM acc.journal_entries WHERE status = 'draft'")
    raw_close_year(db, "2026")
    for action in (lambda: service(db).unpost(posted), lambda: draft(db, e)):
        with pytest.raises(BusinessError, match="مقفولة"):
            action()


def test_engineer_with_a_payment_is_not_deleted(owed):
    db = owed["db"]
    other = engineer(db, "محمد سعيد")
    pid = draft(db, other, 10)
    with pytest.raises(BusinessError, match="سداد"):
        SalesEngineerService(db).delete_engineer(other)
    service(db).delete_payment(pid)
    SalesEngineerService(db).delete_engineer(other)


# ---- إلغاء ترحيل صرف اتسدد منه ----------------------------------------------------------------------
def test_paid_commission_is_not_unposted(owed):
    db, e, cid = owed["db"], owed["eng"], owed["cid"]
    pid = pay(db, e, 10000)
    with pytest.raises(BusinessError, match="10,000.00.*EP-2026-00001"):
        commissions(db).unpost(cid)
    assert commissions(db).get_commission(cid)["status"] == "posted" and team(db, e)["left"] == 5000
    service(db).unpost(pid)
    commissions(db).unpost(cid)
    assert team(db, e)["left"] == 0


def test_commission_covered_by_the_rest_is_unposted(owed):
    db, e = owed["db"], owed["eng"]
    big = order(owed, "A-2", e)
    sale(owed, big, "2026-01-10", 1000000)
    commission(db, big, JAN)                                                               # 30,000 كمان
    pay(db, e, 10000)
    commissions(db).unpost(owed["cid"])                                                    # الباقي 20,000 بيغطي
    assert team(db, e)["left"] == 20000


def test_deduction_is_unposted_even_when_he_owes_us(owed):
    """إلغاء حركة خصم بيزوّد رصيده ← مايتمنعش."""
    db, pid, e = owed["db"], owed["pid"], owed["eng"]
    pay(db, e, 15000)
    sale(owed, pid, "2026-01-25", -50000)
    cid = commission(db, pid, FEB)
    assert team(db, e)["left"] == -1500
    commissions(db).unpost(cid)
    assert team(db, e)["left"] == 0


# ---- أكتر من جهاز -----------------------------------------------------------------------------------
def test_old_version_is_refused_in_every_action(owed):
    db, e = owed["db"], owed["eng"]
    pid = draft(db, e)
    old = version(db, pid)
    service(db).save_payment(pid, data(db, e, 7000), expected_version=old)
    for action in (lambda: service(db).save_payment(pid, data(db, e), expected_version=old), lambda: service(db).post(pid, old),
                   lambda: service(db).delete_payment(pid, old)):
        with pytest.raises(ConcurrentEditError):
            action()
    service(db).post(pid)
    with pytest.raises(ConcurrentEditError):
        service(db).unpost(pid, old)


def test_two_devices_post_the_same_draft_at_once(owed, device2):
    db, e = owed["db"], owed["eng"]
    pid = draft(db, e)
    v = version(db, pid)
    out = at_once(lambda: service(db).post(pid, v), lambda: service(device2).post(pid, v))
    assert sorted(type(x).__name__ for x in out) == ["ConcurrentEditError", "str"]
    assert len(lines(db, pid)) == 2 and team(db, e)["paid"] == 6000


def test_two_devices_pay_the_same_engineer_at_once(owed, device2):
    """كل واحد شايف المتبقي 15,000 وبيدفع 10,000 ← التاني بيتنبّه بالمتبقي الجديد ومابيترحّلش لوحده."""
    from app.services.engineer_payment_service import PaymentWarnings
    db, e = owed["db"], owed["eng"]
    a, b = draft(db, e, 10000), draft(db, e, 10000)
    seen = accept(db, a), accept(db, b)
    out = at_once(lambda: service(db).post(a, accepted=seen[0]), lambda: service(device2).post(b, accepted=seen[1]))
    late = next(x for x in out if isinstance(x, PaymentWarnings))
    assert sum(isinstance(x, str) for x in out) == 1 and late.figures["over"] == 5000
    assert team(db, e)["paid"] == 10000


def test_two_devices_empty_the_same_treasury_at_once(owed, device2):
    from app.services.engineer_payment_service import PaymentWarnings
    db, e = owed["db"], owed["eng"]
    other = engineer(db, "محمد سعيد")
    big = order(owed, "A-2", other, percent=20)
    sale(owed, big, "2026-01-10", 1000000)
    commission(db, big, JAN)                                                               # 200,000 له
    leave(owed, 10000)
    a, b = draft(db, e, 8000), draft(db, other, 8000)
    out = at_once(lambda: service(db).post(a), lambda: service(device2).post(b))
    late = next(x for x in out if isinstance(x, PaymentWarnings))
    assert sum(isinstance(x, str) for x in out) == 1 and (late.figures["over"], late.figures["short"]) == (0, 6000)


@pytest.mark.parametrize("kind", ["treasury", "bank"])
@pytest.mark.parametrize("saved", [False, True])
def test_two_devices_save_and_post_from_the_same_source_at_once(owed, device2, monkeypatch, kind, saved):
    """«ترحيل» من غير حفظ قبله: القاعدة بتاخد قفل مشترك على الخزنة مع الكتابة، فلازم البرنامج يقفلها قبلها (وإلا deadlock)."""
    from app.repositories.engineer_payment_repository import EngineerPaymentRepository as Repo
    db, e = owed["db"], owed["eng"]
    other, extra = engineer(db, "محمد سعيد"), {"source_kind": kind, "source_id": treasury(db) if kind == "treasury" else bank(db)}
    rows = [data(db, who, 100, **extra) for who in (e, other)]
    ids = [service(db).save_payment(None, r) if saved else None for r in rows]
    seen = [service(db).figures(r, i) for r, i in zip(rows, ids)]
    meet, name = threading.Barrier(2), "update_payment" if saved else "insert_payment"
    real = getattr(Repo, name)

    def write(*args, **kw):                                                                # الاتنين كتبوا ومحدش رحّل لسه
        got = real(*args, **kw)
        with contextlib.suppress(threading.BrokenBarrierError):
            meet.wait(0.7)
        return got

    monkeypatch.setattr(Repo, name, write)
    out = at_once(*[lambda d=d, i=i, r=r, a=a: service(d).save_payment(i, r, post=True, accepted=a)
                    for d, i, r, a in zip((db, device2), ids, rows, seen)])
    assert [type(x) for x in out] == [int, int], out
    assert (team(db, e)["paid"], team(db, other)["paid"]) == (100, 100)


def test_paying_while_the_commission_is_unposted(owed, device2):
    """السداد وإلغاء الصرف في نفس اللحظة: واحد منهم بس بيعدّي."""
    db, e, cid = owed["db"], owed["eng"], owed["cid"]
    pid = draft(db, e, 10000)
    out = at_once(lambda: service(db).post(pid), lambda: commissions(device2).unpost(cid))
    assert sum(isinstance(x, BusinessError) for x in out) == 1
    assert team(db, e)["left"] in (5000, 0)


def test_two_commissions_of_a_paid_engineer_unposted_at_once(owed, device2):
    db, e = owed["db"], owed["eng"]
    second = order(owed, "A-2", e)
    sale(owed, second, "2026-01-10", 500000)
    cid = commission(db, second, JAN)
    pay(db, e, 10000)                                                                      # الباقي 20,000: واحدة بس تعدّي
    out = at_once(lambda: commissions(db).unpost(owed["cid"]), lambda: commissions(device2).unpost(cid))
    assert sum(isinstance(x, BusinessError) for x in out) == 1 and team(db, e)["left"] == 5000


# ---- القايمة والصلاحيات --------------------------------------------------------------------------------
def test_list_filters_and_pages(owed):
    db, e = owed["db"], owed["eng"]
    other = engineer(db, "محمد سعيد")
    a, b = pay(db, e, 1000, reference_no="REF-9"), draft(db, other, 50, payment_date=D(2026, 7, 1), source_kind="bank", source_id=bank(db))
    s = service(db)
    assert [r["id"] for r in s.list_payments(None, None)] == [b, a]
    assert [r["id"] for r in s.list_payments(None, None, page=2, page_size=1)] == [a]
    for args, expected in (((D(2026, 7, 1), None), [b]), ((None, DAY), [a]), ((None, None, "draft"), [b]), ((None, None, "cancelled"), []),
                           ((None, None, "all", "احمد"), [a]), ((None, None, "all", "ref-9"), [a]), ((None, None, "all", "ep-2026-00001"), [a]),
                           ((None, None, "all", "TRS-001"), [a]), ((None, None, "all", "مسودة"), [b])):
        assert [r["id"] for r in s.list_payments(*args)] == expected, args
    assert [r["id"] for r in s.list_payments(None, None, engineer_id=e)] == [a]
    row = s.list_payments(None, None, engineer_id=e)[0]
    assert (row["label"], row["engineer_name"], row["source_name"], row["amount"]) == ("EP-2026-00001", "أحمد علي", "الخزينة الرئيسية", 1000)
    count = s.count_payments(None, None)
    assert {k: count[k] for k in ("total", "draft", "posted", "cancelled", "posted_amount")} == \
        {"total": 2, "draft": 1, "posted": 1, "cancelled": 0, "posted_amount": 1000}


def test_choices_are_active_and_in_egp(owed):
    db = owed["db"]
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [engineer(db, "محمد سعيد")])
    db.execute("UPDATE cash.treasuries SET is_active = false WHERE code <> 'TRS-001'")
    got = service(db).choices()
    assert [(x["name_ar"], x["is_active"], x["left"]) for x in got["engineers"]] == [("أحمد علي", True, 15000), ("محمد سعيد", False, 0)]
    assert [t["code"] for t in got["treasury"]] == ["TRS-001"]
    assert all(b["is_active"] and b["is_base_currency"] for b in got["bank"])


def test_permissions(owed):
    db, e = owed["db"], owed["eng"]
    pid, ready = draft(db, e), pay(db, e, 100)
    s, mine = service(db), data(db, e, 10)
    base = "sales.engineer_payments"
    SESSION.start({"id": SESSION.user_id, "username": "x", "is_admin": False}, set())
    for action in (lambda: s.list_payments(None, None), lambda: s.get_payment(pid), lambda: s.choices(), lambda: s.movements(e),
                   lambda: s.figures(mine), lambda: s.save_payment(None, {}), lambda: s.post(pid), lambda: s.unpost(ready),
                   lambda: s.delete_payment(pid), lambda: s.cancel_payment(pid)):
        with pytest.raises(PermissionDenied):
            action()
    SESSION.start({"id": SESSION.user_id, "username": "x", "is_admin": False},
                  {f"{base}.{a}" for a in ("view", "create", "save")})
    with pytest.raises(PermissionDenied):
        s.save_payment(None, mine, post=True)
    assert s.save_payment(None, mine)


# ---- أثره في الكشوف -----------------------------------------------------------------------------------
def test_statements_show_the_payment(owed):
    db, e = owed["db"], owed["eng"]
    pay(db, e, 6000)
    start, end = D(2026, 1, 1), D(2026, 12, 31)
    his = StatementService(db).statement("engineer", e, start, end)
    assert (his["debit"], his["credit"], his["end"]) == (6000, 15000, -9000)
    assert GeneralLedgerService(db).statement(date_from=start, date_to=end, party_kind="engineer", party_id=e)["end"] == -9000
    totals = SalesEngineerService(db).overview()["totals"]
    assert (totals["due"], totals["paid"], totals["left"]) == (15000, 6000, 9000)


def test_treasury_bank_and_cash_flow_show_the_payment(owed):
    from app.services.bank_statement_service import BankStatementService
    from app.services.cash_flow_service import CashFlowService
    from app.services.treasury_statement_service import TreasuryStatementService

    db, e = owed["db"], owed["eng"]
    start, end = D(2026, 1, 1), D(2026, 12, 31)
    before = CashFlowService(db).report(start, end)
    pay(db, e, 6000)
    pay(db, e, 4000, source_kind="bank", source_id=bank(db))
    for report, amount, no in ((TreasuryStatementService(db).statement(treasury(db), start, end), 6000, "EP-2026-00001"),
                               (BankStatementService(db).statement(bank(db), start, end), 4000, "EP-2026-00002")):
        row = next(r for r in report["rows"] if no in map(str, r.values()))
        assert row["credit"] == amount and row["party"] == "أحمد علي"
    after = CashFlowService(db).report(start, end)
    assert (after["payments"] - before["payments"], after["difference"]) == (10000, 0)
    assert {r["activity"] for r in after["rows"] if "EP-2026" in str(r.get("source_no"))} == {"op"}
