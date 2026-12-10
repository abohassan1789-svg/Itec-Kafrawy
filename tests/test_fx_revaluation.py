"""اختبارات «💱 إعادة تقييم العملات الأجنبية» (المرحلة 10ب — آخر بند، سكريبت 0065): الحماية في القاعدة · الـ Service
(الأرصدة · السعر · القيدين) · جهازين · الصلاحيات · الشاشة (النموذج 9) · تنبيه «إقفال السنة»."""

from __future__ import annotations

import datetime as dt
import threading
from decimal import Decimal

import psycopg
import pytest

from app.database import migrator

D_ = Decimal
M = dt.date


# ---- أدوات ---------------------------------------------------------------------------------------------
def je(db, d, lines, post=True):
    """قيد يدوي بالـ SQL: (code, مدين, دائن, party=("customer", id) | None, (العملة, السعر, المبلغ بالعملة) | None)."""
    eid = db.fetch_value("INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES "
                         "(%s, (SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date), "
                         "'قيد') RETURNING id", [d, d])
    for n, (code, dr, cr, party, fc) in enumerate(lines, start=1):
        cols = {"customer": None, "supplier": None}
        if party:
            cols[party[0]] = party[1]
        db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, customer_id, "
                   "supplier_id, currency_code, fx_rate, amount_fc) VALUES (%s, %s, "
                   "(SELECT id FROM acc.accounts WHERE code = %s), %s, %s, %s, %s, %s, %s, %s)",
                   [eid, n, code, dr, cr, cols["customer"], cols["supplier"], *(fc or (None, None, None))])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def rate(db, code, day, value):
    db.execute("INSERT INTO core.exchange_rates (currency_id, rate_date, rate) VALUES "
               "((SELECT id FROM core.currencies WHERE code = %s), %s, %s)", [code, day, value])


def customer(db, name="شركة النيل"):
    group = db.fetch_value("SELECT id FROM party.customer_groups ORDER BY id LIMIT 1")
    return db.fetch_value("INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                          "VALUES (%s, %s, %s, 'USD') RETURNING id", [str(abs(hash(name)) % 10000 + 1), name, group])


def supplier(db, name="Delta GmbH"):
    group = db.fetch_value("SELECT id FROM party.supplier_groups ORDER BY id LIMIT 1")
    seq = db.fetch_value("SELECT coalesce(max(seq), 0) + 1 FROM party.suppliers")
    return db.fetch_value("INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                          "VALUES (%s, %s, %s, 'EUR') RETURNING id", [seq, name, group])


# ---- القاعدة -------------------------------------------------------------------------------------------
@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2026', '2026-01-01', '2026-12-31')")
    return temp_db


def _run(db, period):
    return db.fetch_one("INSERT INTO acc.fx_revaluations (period, entry_date, reverse_date, fiscal_year_id, doc_no) "
                        "VALUES (%s, %s, %s, (SELECT id FROM core.fiscal_years LIMIT 1), 'x') "
                        "RETURNING id, doc_no, entry_date, reverse_date, row_version", [period, period, period])


def _fill(db, run_id, rates, lines):
    """الأسعار + السطور + الإجماليات في transaction واحدة (الفحص المؤجّل آخرها).
    ``lines`` = [(account code, customer_id, currency, balance_fc, book, rate)]."""
    with db.atomic() as tx:
        for cur, r in rates.items():
            tx.execute("INSERT INTO acc.fx_revaluation_rates (revaluation_id, currency_code, rate, is_manual) "
                       "VALUES (%s, %s, %s, true)", [run_id, cur, r])
        gain = loss = D_("0")
        for code, cust, cur, fc, book, r in lines:
            new = (D_(fc) * D_(r)).quantize(D_("0.01"))
            diff = new - D_(book)
            gain += diff if diff > 0 else 0
            loss += -diff if diff < 0 else 0
            tx.execute("INSERT INTO acc.fx_revaluation_lines (revaluation_id, account_id, customer_id, currency_code, "
                       "balance_fc, book_amount, rate, new_amount, diff) VALUES (%s, "
                       "(SELECT id FROM acc.accounts WHERE code = %s), %s, %s, %s, %s, %s, %s, %s)",
                       [run_id, code, cust, cur, fc, book, r, new, diff])
        tx.execute("UPDATE acc.fx_revaluations SET line_count = %s, total_gain = %s, total_loss = %s WHERE id = %s",
                   [len(lines), gain, loss, run_id])


def test_accounts_keys_and_rules(db):
    acc = {r["code"]: r for r in db.fetch_all(
        "SELECT code, name_ar, account_type, is_leaf FROM acc.accounts WHERE code IN ('4301', '5401', '4304', '5404')")}
    assert acc["4304"]["name_ar"] == "فروق عملة غير محققة — دائنة" and acc["4304"]["account_type"] == "revenue"
    assert acc["5404"]["name_ar"] == "فروق عملة غير محققة — مدينة" and acc["5404"]["account_type"] == "expense"
    assert acc["4301"]["name_ar"] == "فروق عملة دائنة — محققة" and acc["5401"]["name_ar"] == "فروق عملة مدينة — محققة"
    keys = {r["key"]: r["code"] for r in db.fetch_all(
        "SELECT d.key, a.code FROM acc.default_accounts d LEFT JOIN acc.accounts a ON a.id = d.account_id "
        "WHERE d.key LIKE 'fx%%'")}
    assert keys == {"fx_gain": "4301", "fx_loss": "5401", "fx_unreal_gain": "4304", "fx_unreal_loss": "5404"}
    rules = {(r["doc_type"], r["role"]): r["side"] for r in db.fetch_all(
        "SELECT doc_type, role, side FROM acc.posting_rules WHERE doc_type LIKE 'fx_revaluation%%'")}
    assert rules == {("fx_revaluation", "balance"): "dr", ("fx_revaluation", "gain"): "cr",
                     ("fx_revaluation", "loss"): "dr", ("fx_revaluation_rev", "balance"): "cr",
                     ("fx_revaluation_rev", "gain"): "dr", ("fx_revaluation_rev", "loss"): "cr"}
    assert db.fetch_value("SELECT prefix FROM core.document_types WHERE code = 'fx_revaluation'") == "REV"


def test_runs_numbering_order_and_guards(db):
    r1 = _run(db, M(2026, 10, 15))
    assert r1["doc_no"] == "REV-2026-00001" and r1["entry_date"] == M(2026, 10, 31)
    assert r1["reverse_date"] == M(2026, 11, 1)
    with pytest.raises(psycopg.errors.RaiseException, match="لسه مااترحّلتش"):
        _run(db, M(2026, 11, 1))                               # مسودة واحدة بس
    _fill(db, r1["id"], {"USD": "50"}, [("110101", None, "USD", "100", "4800", "50")])
    # الإجماليات لازم = السطور · السطر محسوب صح · سعر السطر = سعر المستند
    with pytest.raises(psycopg.errors.RaiseException, match="مش زي السطور"):
        db.execute("UPDATE acc.fx_revaluations SET total_gain = 5 WHERE id = %s", [r1["id"]])
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO acc.fx_revaluation_lines (revaluation_id, account_id, currency_code, balance_fc, "
                   "book_amount, rate, new_amount, diff) VALUES (%s, (SELECT id FROM acc.accounts WHERE code = '110201'),"
                   " 'USD', 10, 480, 50, 501, 21)", [r1["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="مش سعر الإقفال"):
        db.execute("UPDATE acc.fx_revaluation_rates SET rate = 51 WHERE revaluation_id = %s", [r1["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="الأساسية"):
        db.execute("INSERT INTO acc.fx_revaluation_rates (revaluation_id, currency_code, rate, is_manual) "
                   "VALUES (%s, 'EGP', 1, true)", [r1["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="مابتتعدّلش"):
        db.execute("UPDATE acc.fx_revaluation_lines SET book_amount = 1 WHERE revaluation_id = %s", [r1["id"]])
    # الترحيل من غير القيدين ← ممنوع (الفحص المؤجّل)
    with pytest.raises(psycopg.errors.RaiseException, match="من غير قيد التقييم"):
        db.execute("UPDATE acc.fx_revaluations SET status = 'posted' WHERE id = %s", [r1["id"]])
    # مسح المسودة ← الرقم بيرجع للجاية
    db.execute("DELETE FROM acc.fx_revaluations WHERE id = %s", [r1["id"]])
    assert db.fetch_value("SELECT count(*) FROM acc.fx_revaluation_lines") == 0
    r1 = _run(db, M(2026, 10, 1))
    assert r1["doc_no"] == "REV-2026-00001"
    # شهر بصفر (مفيش أرصدة) بيترحّل من غير قيود
    db.execute("UPDATE acc.fx_revaluations SET status = 'posted' WHERE id = %s", [r1["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="اتقيّم واترحّل قبل كده"):
        _run(db, M(2026, 10, 1))
    with pytest.raises(psycopg.errors.RaiseException, match="مش قبله"):
        _run(db, M(2026, 8, 1))
    r2 = _run(db, M(2026, 11, 1))                            # أي شهر بعده (مش لازم بالترتيب)
    assert r2["doc_no"] == "REV-2026-00002"
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل — مايتمسحش"):
        db.execute("DELETE FROM acc.fx_revaluations WHERE id = %s", [r1["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="ثابتين"):
        db.execute("UPDATE acc.fx_revaluations SET doc_no = 'REV-X' WHERE id = %s", [r2["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="لآخر شهر بس"):
        db.execute("UPDATE acc.fx_revaluations SET status = 'draft' WHERE id = %s", [r1["id"]])
    # مسودة التقييم بتمنع قفل السنة / تغيير مدتها
    with pytest.raises(psycopg.errors.RaiseException, match="وتقييم عملات"):
        db.execute("UPDATE core.fiscal_years SET end_date = '2026-10-31' WHERE year_code = '2026'")
    assert "acc.fx_revaluations" in db.fetch_value(
        "SELECT prosrc FROM pg_proc WHERE proname = 'fiscal_years_voucher_guard'")
    # ديسمبر: القيد العكسي 01/01/2027 ← الترحيل ممنوع لحد ما السنة الجاية تتعمل
    db.execute("DELETE FROM acc.fx_revaluations WHERE id = %s", [r2["id"]])
    dec = _run(db, M(2026, 12, 1))
    assert dec["doc_no"] == "REV-2026-00002" and dec["reverse_date"] == M(2027, 1, 1)
    with pytest.raises(psycopg.errors.RaiseException, match="لسه مااتعملتش"):
        db.execute("UPDATE acc.fx_revaluations SET status = 'posted' WHERE id = %s", [dec["id"]])
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2027', '2027-01-01', '2027-12-31')")
    db.execute("UPDATE acc.fx_revaluations SET status = 'posted' WHERE id = %s", [dec["id"]])
    idx = {r["indexdef"] for r in db.fetch_all(
        "SELECT indexdef FROM pg_indexes WHERE tablename LIKE 'fx_revaluation%%'")}
    for col in ("fiscal_year_id", "created_by", "posted_by", "revaluation_id", "account_id", "customer_id",
                "supplier_id", "employee_id", "partner_id", "currency_code"):
        assert any(f"({col}" in d for d in idx), col


def test_closed_year_and_children_guards(db):
    from tests.helpers import raw_close_year

    run = _run(db, M(2026, 5, 1))["id"]
    _fill(db, run, {"USD": "50"}, [("110101", None, "USD", "100", "4800", "50")])
    db.execute("UPDATE acc.fx_revaluations SET status = 'draft' WHERE id = %s", [run])
    db.execute("DELETE FROM acc.fx_revaluations WHERE id = %s", [run])
    raw_close_year(db, "2026")
    with pytest.raises(psycopg.errors.RaiseException, match="مقفولة"):
        _run(db, M(2026, 6, 1))


# ---- الـ Service ---------------------------------------------------------------------------------------
from app.database.db import Database  # noqa: E402
from app.security.session import SESSION  # noqa: E402
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService  # noqa: E402
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied  # noqa: E402
from app.services.fx_revaluation_service import FxRevaluationService  # noqa: E402
from app.services.permissions_sync_service import PermissionsSyncService  # noqa: E402

PERM = "acc.fx_revaluation"


@pytest.fixture()
def env(temp_db):
    migrator.migrate(temp_db)
    db = temp_db
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2026', '2026-01-01', '2026-12-31')")
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    cust, sup = customer(db), supplier(db)
    # مثال المستخدم: عميل اشترى بـ 100$ بسعر 48 · مورد ليه 50€ بسعر 53 · الخزنة فيها 20$ بسعر 49.
    je(db, "2026-11-10", [("1103", 4800, 0, ("customer", cust), ("USD", 48, 100)), ("4101", 0, 4800, None, None)])
    je(db, "2026-11-12", [("5202", 2650, 0, None, None), ("2101", 0, 2650, ("supplier", sup), ("EUR", 53, 50))])
    je(db, "2026-11-15", [("110101", 980, 0, None, ("USD", 49, 20)), ("4101", 0, 980, None, None)])
    rate(db, "USD", "2026-11-30", "50")
    rate(db, "EUR", "2026-11-28", "54")                     # أقدم من آخر الشهر ← تنبيه
    yield {"db": db, "svc": FxRevaluationService(db), "cust": cust, "sup": sup}
    SESSION.clear()


def ver(svc, run_id):
    return svc.get_run(run_id)["row_version"]


def bal(db, code, upto, party=None):
    """رصيد الحساب بالجنيه (والعملة) لحد تاريخ — من القيود المرحّلة."""
    return db.fetch_one(
        "SELECT coalesce(sum(l.debit - l.credit), 0) AS egp, "
        "coalesce(sum(CASE WHEN l.debit > 0 THEN l.amount_fc ELSE -l.amount_fc END), 0) AS fc "
        "FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
        "WHERE l.account_id = (SELECT id FROM acc.accounts WHERE code = %s) AND e.entry_date <= %s "
        "AND (%s::int IS NULL OR l.customer_id = %s OR l.supplier_id = %s)", [code, upto, party, party, party])


def entry_of(db, run_id, kind="fx_revaluation"):
    return [(r["code"], r["debit"], r["credit"], r["currency_code"]) for r in db.fetch_all(
        "SELECT a.code, l.debit, l.credit, l.currency_code FROM acc.journal_lines l "
        "JOIN acc.journal_entries e ON e.id = l.entry_id JOIN acc.accounts a ON a.id = l.account_id "
        "WHERE e.source_type = %s AND e.source_id = %s ORDER BY l.line_no", [kind, run_id])]


def clerk(db, *actions):
    admin_id = db.fetch_value("SELECT id FROM sec.app_users WHERE username = %s", [DEFAULT_ADMIN_USERNAME])
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {f"{PERM}.{a}" for a in actions})


def test_compute_rates_and_preview(env):
    db, svc = env["db"], env["svc"]
    assert svc.next_period(M(2026, 12, 10)) == M(2026, 11, 1)            # آخر شهر خلص ولسه مااتقيّمش
    s = svc.month_state(M(2026, 11, 1))
    assert s["allowed_new"] and s["run"] is None and s["count"] == 3
    rows = {r["kind"]: r for r in s["rows"]}
    assert [r["kind"] for r in s["rows"]] == ["treasury", "customer", "supplier"]
    c = rows["customer"]
    assert (c["balance_fc"], c["book_amount"], c["rate"], c["new_amount"], c["diff"]) == (
        D_("100"), D_("4800"), D_("50"), D_("5000.00"), D_("200.00"))
    assert rows["supplier"]["diff"] == D_("-50.00") and rows["treasury"]["diff"] == D_("20.00")
    assert (s["gain"], s["loss"], s["net"]) == (D_("220.00"), D_("50.00"), D_("170.00"))
    rates = {r["currency_code"]: r for r in s["rates"]}
    assert rates["USD"]["rate"] == D_("50") and not rates["USD"]["old"] and not rates["USD"]["is_manual"]
    assert rates["EUR"]["old"] and rates["EUR"]["auto_rate_date"] == M(2026, 11, 28)
    # القيد: سطر لكل رصيد + أرباح + خسائر · والعكسي بالعكس — متوازنين
    entry = [(e["account_code"], e["debit"], e["credit"]) for e in s["entry"]]
    assert entry == [("110101", D_("20.00"), D_("0")), ("1103", D_("200.00"), D_("0")),
                     ("2101", D_("0"), D_("50.00")), ("5404", D_("50.00"), D_("0")), ("4304", D_("0"), D_("220.00"))]
    rev = {(e["account_code"], e["debit"], e["credit"]) for e in s["reverse"]}
    assert rev == {(a, cr, dr) for a, dr, cr in entry}
    # السعر بيتعدّل (معاينة) ← اليدوي
    s2 = svc.month_state(M(2026, 11, 1), rates={"EUR": "52"})
    assert {r["currency_code"]: r["is_manual"] for r in s2["rates"]} == {"EUR": True, "USD": False}
    assert (s2["gain"], s2["loss"]) == (D_("270.00"), D_("0"))
    with pytest.raises(BusinessError, match="أكبر من صفر"):
        svc.month_state(M(2026, 11, 1), rates={"EUR": "-1"})


def test_service_flow(env):
    db, svc, cust = env["db"], env["svc"], env["cust"]
    nov = svc.save_draft(M(2026, 11, 20), {"EUR": "52"})
    run = svc.get_run(nov)
    assert run["doc_no"] == "REV-2026-00001" and run["status"] == "draft"
    assert (run["entry_date"], run["reverse_date"]) == (M(2026, 11, 30), M(2026, 12, 1))
    assert (run["line_count"], run["total_gain"], run["total_loss"]) == (3, D_("270.00"), D_("0.00"))
    # تعديل السعر في المسودة (يرجع للأوتوماتيك) ← يتحفظ ويتحسب
    svc.save_draft(M(2026, 11, 1), {"EUR": "54"}, run_id=nov, expected_version=ver(svc, nov))
    assert svc.get_run(nov)["total_loss"] == D_("50.00")
    assert svc.month_state(M(2026, 11, 1), rates={"EUR": "52"})["dirty"]
    svc.save_draft(M(2026, 11, 1), {"EUR": "52"}, run_id=nov, expected_version=ver(svc, nov))
    # سند جديد بعملة بتاريخ قبل آخر الشهر ← «الأرقام اتغيّرت»
    je(db, "2026-11-20", [("110101", 500, 0, None, ("USD", 50, 10)), ("4101", 0, 500, None, None)])
    s = svc.month_state(M(2026, 11, 1))
    assert s["stale"] and "سند" in s["message"]
    with pytest.raises(BusinessError, match="الأرقام اتغيّرت"):
        svc.post(nov, ver(svc, nov))
    svc.recalculate(nov, ver(svc, nov))
    assert svc.month_state(M(2026, 11, 1))["message"] == ""
    # سعر الدولار اتغيّر في «أسعار الصرف» ← «الأرقام اتغيّرت» (واليدوي بتاع اليورو مابيتلمسش)
    db.execute("UPDATE core.exchange_rates SET rate = 50.5 WHERE rate_date = '2026-11-30'")
    assert "سعر USD" in svc.month_state(M(2026, 11, 1))["message"]
    svc.recalculate(nov, ver(svc, nov))
    rates = {r["currency_code"].strip(): r for r in svc.repository.run_rates(nov)}
    assert rates["USD"]["rate"] == D_("50.5") and not rates["USD"]["is_manual"]
    assert rates["EUR"]["rate"] == D_("52") and rates["EUR"]["is_manual"]
    # الترحيل: القيدين (آخر الشهر + أول اللي بعده) من غير عملة
    assert svc.post(nov, ver(svc, nov)) == "REV-2026-00001"
    run = svc.get_run(nov)
    gain = run["total_gain"]                                     # 1103: 250 · 110101: 30×50.5−1480 = 35 · 2101: +50
    assert (gain, run["total_loss"]) == (D_("335.00"), D_("0.00"))
    e1, e2 = entry_of(db, nov), entry_of(db, nov, "fx_revaluation_rev")
    assert all(cur is None for *_x, cur in e1 + e2)
    assert ("4304", D_("0"), gain, None) in e1 and ("4304", gain, D_("0"), None) in e2
    assert db.fetch_value("SELECT entry_date FROM acc.journal_entries WHERE source_type = 'fx_revaluation_rev' "
                          "AND source_id = %s", [nov]) == M(2026, 12, 1)
    # مثال المستخدم: العميل آخر نوفمبر 100$ = 5,050 · أول ديسمبر رجع 4,800 · والرصيد بالعملة 100$ زي ما هو
    assert dict(bal(db, "1103", M(2026, 11, 30), cust)) == {"egp": D_("5050.00"), "fc": D_("100.00")}
    assert dict(bal(db, "1103", M(2026, 12, 1), cust)) == {"egp": D_("4800.00"), "fc": D_("100.00")}
    assert bal(db, "4304", M(2026, 12, 31))["egp"] == 0
    # سند القبض بسعر 51 بيقفل الفاتورة بسعرها (4,800) والفرق المحقق على 4301 — من غير ما يعرف حاجة عن التقييم
    je(db, "2026-12-15", [("110101", 5100, 0, None, ("USD", 51, 100)),
                          ("1103", 0, 4800, ("customer", cust), ("USD", 48, 100)), ("4301", 0, 300, None, None)])
    assert dict(bal(db, "1103", M(2026, 12, 31), cust)) == {"egp": D_("0.00"), "fc": D_("0.00")}
    assert -bal(db, "4301", M(2026, 12, 31))["egp"] - bal(db, "4304", M(2026, 12, 31))["egp"] == D_("300.00")
    # مش قبل آخر شهر مترحّل · الشهر مرة واحدة
    with pytest.raises(BusinessError, match="مش قبله"):
        svc.save_draft(M(2026, 10, 1))
    with pytest.raises(BusinessError, match="قبل كده"):
        svc.save_draft(M(2026, 11, 1))
    # إلغاء الترحيل ← القيدين بيتمسحوا · وبعدين ترحيل تاني
    svc.unpost(nov, ver(svc, nov))
    assert svc.get_run(nov)["status"] == "draft" and entry_of(db, nov) == [] and entry_of(
        db, nov, "fx_revaluation_rev") == []
    svc.recalculate(nov, ver(svc, nov))          # سند القبض (ديسمبر) مابيأثرش على نوفمبر
    svc.post(nov, ver(svc, nov))
    # ديسمبر: القيد العكسي 01/01/2027 ← الترحيل ممنوع لحد ما السنة الجاية تتعمل
    rate(db, "USD", "2026-12-31", "52")
    dec = svc.save_draft(M(2026, 12, 1))
    s = svc.month_state(M(2026, 12, 1))
    assert "2027 لسه مااتعملتش" in s["post_block"] and s["count"] == 2      # العميل اتقفل بالعملة ← مش داخل
    with pytest.raises(BusinessError, match="2027 لسه مااتعملتش"):
        svc.post(dec, ver(svc, dec))
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2027', '2027-01-01', '2027-12-31')")
    svc.post(dec, ver(svc, dec))
    assert svc.get_run(dec)["doc_no"] == "REV-2026-00002"
    with pytest.raises(BusinessError, match="لآخر شهر بس"):
        svc.unpost(nov, ver(svc, nov))
    svc.unpost(dec, ver(svc, dec))
    # row_version · المسح ورقمه بيرجع
    old = ver(svc, dec)
    svc.recalculate(dec, old)
    with pytest.raises(ConcurrentEditError):
        svc.post(dec, old)
    svc.delete_draft(dec, ver(svc, dec))
    assert svc.get_run(svc.save_draft(M(2026, 12, 1)))["doc_no"] == "REV-2026-00002"
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity = 'acc.fx_revaluations'") >= 12


def test_missing_rate_and_permissions(env):
    db, svc = env["db"], env["svc"]
    db.execute("INSERT INTO core.currencies (code, name_ar, is_base) VALUES ('SAR', 'ريال سعودي', false)")
    je(db, "2026-11-05", [("1103", 1300, 0, ("customer", env["cust"]), ("SAR", 13, 100)),
                          ("4101", 0, 1300, None, None)])
    s = svc.month_state(M(2026, 11, 1))
    assert s["missing"] == ["SAR"] and s["entry"] == []
    with pytest.raises(BusinessError, match="مفيش سعر لـ SAR"):
        svc.save_draft(M(2026, 11, 1))
    run = svc.save_draft(M(2026, 11, 1), {"SAR": "13.3"})
    assert svc.get_run(run)["line_count"] == 4
    # الصلاحيات
    clerk(db, "view", "create", "save")
    with pytest.raises(PermissionDenied):
        svc.post(run, ver(svc, run))
    with pytest.raises(PermissionDenied):
        svc.delete_draft(run, ver(svc, run))
    clerk(db, "view")
    with pytest.raises(PermissionDenied):
        svc.save_draft(M(2026, 11, 1), {"SAR": "13"}, run_id=run, expected_version=ver(svc, run))
    # مفيش أرصدة أجنبية ← مفيش حاجة تتقيّم
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    svc.delete_draft(run, ver(svc, run))
    with pytest.raises(BusinessError, match="مفيش أرصدة بعملة أجنبية"):
        svc.save_draft(M(2026, 1, 1))


def test_two_devices_same_month(env):
    db = env["db"]
    s1, s2 = env["svc"], FxRevaluationService(Database(db.settings))
    try:
        done: dict[str, object] = {}

        def run(name, fn):
            try:
                done[name] = fn()
            except Exception as exc:  # noqa: BLE001
                done[name] = exc

        def both(fn1, fn2):
            done.clear()
            threads = [threading.Thread(target=run, args=("x", fn1)), threading.Thread(target=run, args=("y", fn2))]
            for t in threads:
                t.start()
            for t in threads:
                t.join(20)

        # الاتنين بيحفظوا نفس الشهر في نفس اللحظة ← مسودة واحدة بس
        both(lambda: s1.save_draft(M(2026, 11, 1)), lambda: s2.save_draft(M(2026, 11, 1)))
        ok = [v for v in done.values() if isinstance(v, int)]
        bad = [v for v in done.values() if isinstance(v, Exception)]
        assert len(ok) == 1 and len(bad) == 1 and isinstance(bad[0], BusinessError), done
        run_id = ok[0]
        assert db.fetch_value("SELECT count(*) FROM acc.fx_revaluations") == 1
        # الاتنين فاتحين نفس المسودة ودوسوا «ترحيل» في نفس اللحظة ← واحد بس بيرحّل (ومفيش قيود مكررة)
        v = ver(s1, run_id)
        both(lambda: s1.post(run_id, v), lambda: s2.post(run_id, v))
        assert sorted(type(x).__name__ for x in done.values()) == ["ConcurrentEditError", "str"], done
        assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type LIKE 'fx_revaluation%%'") == 2
        # جهاز تاني رحّل الشهر ← «حفظ مسودة» لنفس الشهر من الجهاز الأول ← رسالة ومفيش تكرار
        with pytest.raises(BusinessError, match="قبل كده"):
            s2.save_draft(M(2026, 11, 1))
        # جهاز بيلغي الترحيل وجهاز بيلغيه في نفس اللحظة ← واحد بس
        v = ver(s1, run_id)
        both(lambda: s1.unpost(run_id, v), lambda: s2.unpost(run_id, v))
        assert sorted(type(x).__name__ for x in done.values()) == ["ConcurrentEditError", "NoneType"], done
        assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type LIKE 'fx_revaluation%%'") == 0
    finally:
        s2.db.close()


def test_registry():
    from app.services import permission_registry as reg

    t = reg.find_target("acc", "fx_revaluation")
    assert t.name_ar == "إعادة تقييم العملات" and t.icon == "💱"
    assert t.actions == ("view", "create", "save", "delete", "post", "unpost", "export")


def test_year_closing_warning(env):
    """«إقفال السنة»: تنبيه (مش منع) لو ديسمبر مااتقيّمش وفيه أرصدة أجنبية · ✔ لو اتقيّم · المسودة بتمنع."""
    from app.services.year_closing_service import YearClosingService

    db, svc = env["db"], env["svc"]
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2027', '2027-01-01', '2027-12-31')")
    year = db.fetch_value("SELECT id FROM core.fiscal_years WHERE year_code = '2026'")
    yc = YearClosingService(db)

    def fx_check():
        return next(c for c in yc.review(year)["checks"] if "اتقيّم" in c["text"])

    c = fx_check()
    assert c["kind"] == "wr" and "ديسمبر 2026 مااتقيّمش" in c["text"] and c["fix"] == "fx_revaluation"
    rate(db, "USD", "2026-12-31", "51")
    rate(db, "EUR", "2026-12-31", "53")
    dec = svc.save_draft(M(2026, 12, 1))
    assert any("إعادة تقييم عملات 1" in x["text"] and x["kind"] == "no" for x in yc.review(year)["checks"])
    svc.post(dec, ver(svc, dec))
    c = fx_check()
    assert c["kind"] == "ok" and "REV-2026-00001" in c["text"]


# ---- الشاشة ------------------------------------------------------------------------------------------
import os  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture()
def ui(env, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from app.ui.common import messages

    app = QApplication.instance() or QApplication([])
    shown: list[str] = []
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, text: True)
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(FxRevaluationService, "next_period", lambda self, today=None: M(2026, 11, 1))
    env.update(app=app, shown=shown)
    return env


def make_screen(db):
    from app.ui.screens.fx_revaluation_screen import FxRevaluationScreen

    return FxRevaluationScreen(FxRevaluationService(db))


def test_screen_flow(ui):
    db, shown = ui["db"], ui["shown"]
    screen = make_screen(db)
    assert screen.period == M(2026, 11, 1) and screen.run is None
    assert "⏳" in screen.month_combo.currentText()
    # الأرقام الكبيرة + أسعار الإقفال
    assert (screen.gain_value.text(), screen.loss_value.text(), screen.net_value.text(), screen.count_value.text()) == (
        "220.00", "50.00", "170.00", "3")
    assert screen.net_caption.text() == "صافي مكسب" and screen.status_badge.text().startswith("جديد")
    assert screen.rate_table.rowCount() == 2 and set(screen.rate_inputs) == {"EUR", "USD"}
    assert "اتاخد سعر 28/11/2026" in screen.rate_table.item(0, 4).text()          # EUR أقدم من آخر الشهر
    assert screen.draft_button.isEnabled() and not screen.post_button.isEnabled()
    assert not screen.big_post_button.isEnabled() and "جاهز" in screen.ready_label.text()
    # تعديل السعر (معاينة) ← الأرقام بتتغيّر
    screen.rate_inputs["EUR"].setText("52")
    screen._rate_changed("EUR", screen.rate_inputs["EUR"])
    assert screen.gain_value.text() == "270.00" and screen.loss_value.text() == "0.00"
    assert "اتعدّل في المستند" in screen.rate_table.item(0, 4).text()
    # «👁 التفاصيل»: الأرصدة · القيد · العكسي
    screen.open_details()
    d = screen.details
    assert d.tabs.count() == 3 and d.balance_table.rowCount() == 3
    assert d.entry_table.rowCount() == 4 and d.reverse_table.rowCount() == 4                  # 3 أرصدة + أرباح
    assert d.entry_table.item(3, 0).text() == "4304" and d.reverse_table.item(3, 4).text() == "270.00"
    # حفظ مسودة ← ترحيل التقييم + العكسي
    screen.save_draft()
    assert "REV-2026-00001" in shown[-1] and screen.run["status"] == "draft"
    assert "📝" in screen.month_combo.currentText() and screen.big_post_button.isEnabled()
    assert screen.rate_inputs["EUR"].text() == "52.0000"                     # اليدوي اتحفظ
    # سند جديد بعملة ← «الأرقام اتغيّرت» ← «إعادة حساب»
    je(db, "2026-11-21", [("110101", 500, 0, None, ("USD", 50, 10)), ("4101", 0, 500, None, None)])
    screen.reload()
    assert "الأرقام اتغيّرت" in screen.message_label.text() and not screen.post_button.isEnabled()
    screen.recalculate()
    assert screen.post_button.isEnabled() and screen.count_value.text() == "3"
    screen.post_run()
    assert "اترحّل" in shown[-1] and "01/12/2026" in shown[-1] and screen.run["status"] == "posted"
    assert "✔" in screen.month_combo.currentText() and screen.unpost_button.isEnabled()
    assert not screen.rate_inputs and not screen.draft_button.isEnabled()               # المترحّل قراية بس
    # شهر قبل آخر مترحّل مش متاح
    screen.select_month(M(2026, 9, 1))
    assert "مش قبله" in screen.message_label.text() and not screen.draft_button.isEnabled()
    # ديسمبر: المسودة ماشية والترحيل ممنوع لحد 2027
    screen.select_month(M(2026, 12, 1))
    rate(db, "USD", "2026-12-31", "51")
    rate(db, "EUR", "2026-12-31", "53")
    screen.reload()
    screen.save_draft()
    assert not screen.post_button.isEnabled() and "2027 لسه مااتعملتش" in screen.ready_label.text()
    screen.delete_run()
    assert screen.run is None
    # نوفمبر: إلغاء الترحيل
    screen.select_month(M(2026, 11, 1))
    screen.unpost_run()
    assert screen.run["status"] == "draft" and "رجع مسودة" in shown[-1]
    screen.deleteLater()


def test_screen_registry():
    from app.ui.screen_registry import SCREEN_FACTORIES

    assert "fx_revaluation" in SCREEN_FACTORIES
