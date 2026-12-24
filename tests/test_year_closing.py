"""اختبارات «إقفال السنة» (0058 + year_closing_service + الشاشة — النموذج 10): قيد الإقفال سطر لكل حساب (حتى اللي
«لازم مركز تكلفة») على «الأرباح المحتجزة» · الخسارة · اللقطة · بيمنع (ماخلصتش · الترتيب · الجديدة مش موجودة · قيود
ومستندات مسودة · فروق تكلفة) · القاعدة بتحمي · السنة المقفولة بتمنع الترحيل · إلغاء الإقفال بالسبب · الميزان قبل وبعد ·
الربح المتاح زي ما هو · الصلاحيات وكلمة السر · **جهازين** · الشاشة والتنبيه في الواجهة الرئيسية."""

from __future__ import annotations

import datetime as dt
import gc
import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decimal import Decimal

import psycopg
import pytest
from PySide6.QtWidgets import QApplication, QWidget

from app.database import migrator
from app.database.db import Database
from app.security.password_hasher import PasswordHasher
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError, PermissionDenied
from app.services.partner_transaction_service import PartnerTransactionService
from app.services.permission_service import PermissionService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.trial_balance_service import TrialBalanceService
from app.services.user_service import UserService
from app.services.year_closing_service import YearClosingService
from app.ui.common import messages
from tests.helpers import raw_close_year

D = Decimal
FAST = PasswordHasher(1_000)
TODAY = dt.date.today()
LAST = TODAY.year + 1                         # السنين من 2024 لحد السنة الجاية (السنة الحالية لسه ماخلصتش)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def env(qapp, temp_db, monkeypatch):
    migrator.migrate(temp_db)
    db = temp_db
    for y in range(2024, LAST + 1):
        db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES (%s, %s, %s)",
                   [str(y), dt.date(y, 1, 1), dt.date(y, 12, 31)])
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    shown: list[str] = []
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, _text: True)
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    years = {int(r["year_code"]): int(r["id"]) for r in db.fetch_all("SELECT id, year_code FROM core.fiscal_years")}
    cc = db.fetch_value("SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    # 2024: مبيعات 10,000 · إيجار 3,000 · مرتبات 1,000 (لازم مركز تكلفة) ← ربح 6,000
    je(db, "2024-03-01", [("110101", 10000, 0), ("4101", 0, 10000)])
    je(db, "2024-04-01", [("5202", 3000, 0), ("110101", 0, 3000)])
    je(db, "2024-05-01", [("5201", 1000, 0, cc), ("110101", 0, 1000)])
    # 2025: مبيعات 2,000 · إيجار 5,000 ← خسارة 3,000
    je(db, "2025-02-01", [("110101", 2000, 0), ("4101", 0, 2000)])
    je(db, "2025-06-01", [("5202", 5000, 0), ("110101", 0, 5000)])
    yield {"db": db, "shown": shown, "service": YearClosingService(db), "years": years, "cc": cc}
    SESSION.clear()
    gc.collect()


def je(db, d, lines, post=True):
    """قيد يدوي بالـ SQL (code, مدين, دائن, مركز تكلفة)."""
    eid = db.fetch_value("INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES "
                         "(%s, (SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date), "
                         "'قيد') RETURNING id", [d, d])
    for n, (code, dr, cr, *cc) in enumerate(lines, start=1):
        db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, cost_center_id) "
                   "VALUES (%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), %s, %s, %s)",
                   [eid, n, code, dr, cr, cc[0] if cc else None])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def bal(db, code, upto=None, *, closing=True):
    return db.fetch_value(
        "SELECT coalesce(sum(l.debit - l.credit), 0) FROM acc.journal_lines l "
        "JOIN acc.journal_entries e ON e.id = l.entry_id AND e.status = 'posted' "
        "WHERE l.account_id = (SELECT id FROM acc.accounts WHERE code = %s) AND (%s::date IS NULL OR e.entry_date <= %s) "
        "AND (%s OR e.source_type <> 'year_closing')", [code, upto, upto, closing])


def closing_lines(db, year_code):
    return {(r["code"], r["debit"], r["credit"], r["cost_center_id"]) for r in db.fetch_all(
        "SELECT a.code, l.debit, l.credit, l.cost_center_id FROM acc.journal_lines l "
        "JOIN acc.journal_entries e ON e.id = l.entry_id JOIN acc.accounts a ON a.id = l.account_id "
        "JOIN acc.year_end_closings c ON c.id = e.source_id AND e.source_type = 'year_closing' "
        "JOIN core.fiscal_years y ON y.id = c.fiscal_year_id WHERE y.year_code = %s AND c.status = 'closed'",
        [year_code])}


def status(db, year_code):
    return db.fetch_value("SELECT status FROM core.fiscal_years WHERE year_code = %s", [year_code])


# ---- الإقفال نفسه ------------------------------------------------------------------------
def test_review_and_close_profit_year(env):
    db, svc, y = env["db"], env["service"], env["years"]
    r = svc.review(y[2024])
    assert (r["total_revenue"], r["total_expense"], r["net_profit"]) == (D("10000.00"), D("4000.00"), D("6000.00"))
    assert (r["retained_before"], r["retained_after"]) == (D("0.00"), D("6000.00"))
    assert r["ready"] and not r["blockers"] and r["entry_date"] == dt.date(2024, 12, 31)
    assert [(l["code"], l["debit"], l["credit"]) for l in r["lines"]] == [
        ("4101", D("10000.00"), 0), ("5201", 0, D("1000.00")), ("5202", 0, D("3000.00")), ("33", 0, D("6000.00"))]
    made = svc.close_year(y[2024], r["fingerprint"])
    assert made["closing_no"] == "YC-2024-00001" and made["net_profit"] == D("6000.00")
    assert status(db, "2024") == "closed"
    # سطر لكل حساب من غير مركز تكلفة (حتى 5201 «لازم مركز تكلفة») + المحتجزة دائن بالربح
    assert closing_lines(db, "2024") == {("4101", D("10000.00"), 0, None), ("5201", 0, D("1000.00"), None),
                                         ("5202", 0, D("3000.00"), None), ("33", 0, D("6000.00"), None)}
    e = db.fetch_one("SELECT entry_date, source_no, entry_no, status FROM acc.journal_entries "
                     "WHERE source_type = 'year_closing'")
    assert e == {"entry_date": dt.date(2024, 12, 31), "source_no": "YC-2024-00001", "entry_no": None,
                 "status": "posted"}
    for code in ("4101", "5201", "5202"):
        assert bal(db, code, "2024-12-31") == 0
    assert bal(db, "33") == D("-6000.00")
    c = db.fetch_one("SELECT * FROM acc.year_end_closings")
    snap = {b["code"]: D(b["balance"]) for b in c["balances"]}
    assert snap == {"110101": D("6000.00"), "33": D("-6000.00")}               # الميزانية آخر 2024 بعد الإقفال
    assert (c["retained_before"], c["retained_after"], c["lines_count"]) == (0, D("6000.00"), 4)
    log = db.fetch_one("SELECT action, details FROM sec.audit_log WHERE entity = 'acc.year_end_closings'")
    assert log["action"] == "lock"
    # السنة المقفولة: مفيش ترحيل ولا مسودة بتاريخها
    with pytest.raises(psycopg.errors.RaiseException, match="مقفولة"):
        je(env["db"], "2024-07-01", [("110101", 5, 0), ("4101", 0, 5)])
    r2 = svc.review(y[2024])
    assert r2["is_closed"] and r2["closing_no"] == "YC-2024-00001" and r2["net_profit"] == D("6000.00")
    assert r2["can_reopen"]


def test_loss_year_and_order(env):
    db, svc, y = env["db"], env["service"], env["years"]
    r = svc.review(y[2025])
    assert any("2024 اللي قبلها لسه مفتوحة" in c["text"] for c in r["blockers"])           # بالترتيب
    with pytest.raises(BusinessError, match="اللي قبلها لسه مفتوحة"):
        svc.close_year(y[2025])
    svc.close_year(y[2024])
    r = svc.review(y[2025])
    assert r["net_profit"] == D("-3000.00") and r["retained_before"] == D("6000.00")
    assert r["retained_after"] == D("3000.00") and r["ready"]
    svc.close_year(y[2025], r["fingerprint"])
    assert closing_lines(db, "2025") == {("4101", D("2000.00"), 0, None), ("5202", 0, D("5000.00"), None),
                                         ("33", D("3000.00"), 0, None)}                  # الخسارة مدين
    assert bal(db, "33") == D("-3000.00")
    # إلغاء إقفال 2024 ممنوع و2025 مقفولة
    r24 = svc.review(y[2024])
    assert not r24["can_reopen"] and "2025" in r24["reopen_note"]
    with pytest.raises(BusinessError, match="الغي إقفالها الأول"):
        svc.reopen_year(y[2024], "غلط")


def test_blockers(env):
    db, svc, y = env["db"], env["service"], env["years"]
    current = svc.review(y[TODAY.year])                                                  # السنة الحالية
    assert any("لسه ماخلصتش" in c["text"] for c in current["blockers"])
    with pytest.raises(BusinessError, match="لسه ماخلصتش"):
        svc.close_year(y[TODAY.year])
    draft = je(db, "2024-08-01", [("110101", 7, 0), ("4101", 0, 7)], post=False)
    sc = db.fetch_value("INSERT INTO inv.stock_counts (count_date, fiscal_year_id, warehouse_id) VALUES "
                        "('2024-09-01', %s, (SELECT id FROM inv.warehouses WHERE is_default)) RETURNING id", [y[2024]])
    r = svc.review(y[2024])
    texts = " | ".join(c["text"] for c in r["blockers"])
    assert "1 قيد يومية مسودة" in texts and "1 مستند مسودة" in texts and "جرد 1" in texts
    assert {c["fix"] for c in r["blockers"]} >= {"journal_entries"}
    with pytest.raises(BusinessError, match="مسودة"):
        svc.close_year(y[2024])
    db.execute("DELETE FROM acc.journal_entries WHERE id = %s", [draft])
    db.execute("DELETE FROM inv.stock_counts WHERE id = %s", [sc])
    # السنة اللي بعدها مش موجودة
    last = svc.review(y[LAST])
    assert any(c["fix"] == "fiscal_years" for c in last["blockers"])
    # «الأرباح المحتجزة» مش متحددة
    db.execute("UPDATE acc.default_accounts SET account_id = NULL WHERE key = 'retained'")
    assert any(c["fix"] == "default_accounts" for c in svc.review(y[2024])["blockers"])
    db.execute("UPDATE acc.default_accounts SET account_id = (SELECT id FROM acc.accounts WHERE code = '33') "
               "WHERE key = 'retained'")
    assert svc.review(y[2024])["ready"]


def test_database_protects_closing_rules(env):
    db, svc, y = env["db"], env["service"], env["years"]
    plain = "UPDATE core.fiscal_years SET status = 'closed', closed_at = now() WHERE year_code = %s"
    with pytest.raises(psycopg.errors.RaiseException, match="من غير قيد إقفال"):
        db.execute(plain, ["2024"])
    with pytest.raises(psycopg.errors.RaiseException, match="قبلها لسه مفتوحة"):
        db.execute(plain, ["2025"])
    with pytest.raises(psycopg.errors.RaiseException, match="لسه ماخلصتش"):
        db.execute(plain, [str(TODAY.year)])
    svc.close_year(y[2024])
    with pytest.raises(psycopg.errors.RaiseException, match="إلغاء الإقفال"):            # الفتح من الشاشة بس
        db.execute("UPDATE core.fiscal_years SET status = 'open', closed_at = NULL WHERE year_code = '2024'")
    with pytest.raises(psycopg.errors.RaiseException, match="مايتمسحش"):
        db.execute("DELETE FROM acc.year_end_closings")
    with pytest.raises(psycopg.errors.RaiseException, match="مابيتعدّلش"):
        db.execute("UPDATE acc.year_end_closings SET net_profit = 1, total_revenue = 1, total_expense = 0, "
                   "retained_after = retained_before + 1")
    with pytest.raises(psycopg.errors.RaiseException, match="اتلغى"):                    # الإلغاء من غير الشاشة
        db.execute("UPDATE acc.year_end_closings SET status = 'cancelled', cancel_reason = 'x', cancelled_at = now()")
    with pytest.raises(psycopg.errors.RaiseException, match="مقفولة"):                    # قيد الإقفال مايتلغيش
        db.execute("UPDATE acc.journal_entries SET status = 'draft' WHERE source_type = 'year_closing'")


def test_reopen_with_reason_and_reclose(env):
    db, svc, y = env["db"], env["service"], env["years"]
    svc.close_year(y[2024])
    with pytest.raises(BusinessError, match="سبب"):
        svc.reopen_year(y[2024], "   ")
    no = svc.reopen_year(y[2024], "فاتورة شراء ديسمبر اتنست")
    assert no == "YC-2024-00001" and status(db, "2024") == "open"
    assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type = 'year_closing'") == 0
    c = db.fetch_one("SELECT status, cancel_reason, cancelled_by FROM acc.year_end_closings")
    assert c["status"] == "cancelled" and c["cancel_reason"] == "فاتورة شراء ديسمبر اتنست" and c["cancelled_by"]
    log = db.fetch_one("SELECT action, details FROM sec.audit_log WHERE entity = 'acc.year_end_closings' "
                       "AND action = 'unlock'")
    assert log["details"]["extra"]["reason"] == "فاتورة شراء ديسمبر اتنست"
    je(db, "2024-12-20", [("110101", 500, 0), ("4101", 0, 500)])                          # المنسي
    made = svc.close_year(y[2024])
    assert made["closing_no"] == "YC-2024-00002" and made["net_profit"] == D("6500.00")
    hist = svc.history()
    assert [h["closing_no"] for h in hist] == ["YC-2024-00002", "YC-2024-00001"]
    assert hist[1]["status_label"].startswith("↩ اتلغى")
    with pytest.raises(BusinessError, match="مالهاش إقفال"):
        svc.reopen_year(y[2025], "x")


def test_trial_balance_before_and_after_closing_and_available_profit(env):
    db, svc, y = env["db"], env["service"], env["years"]
    tb = TrialBalanceService(db)
    partners = PartnerTransactionService(db)
    before = {on: partners.available_profit(on)["available"] for on in (dt.date(2024, 12, 31), dt.date(2025, 6, 30))}

    def row(res, code):
        return next(r for r in res["accounts"] if r["code"] == code)

    full_2024 = tb.trial_balance(dt.date(2024, 1, 1), dt.date(2024, 12, 31))
    svc.close_year(y[2024])
    svc.close_year(y[2025])
    # السنة المقفولة: افتراضياً من غير قيد الإقفال (نفس الأرقام قبل الإقفال) · «بعد الإقفال» ← أصفار والربح في 33
    plain = tb.trial_balance(dt.date(2024, 1, 1), dt.date(2024, 12, 31))
    after = tb.trial_balance(dt.date(2024, 1, 1), dt.date(2024, 12, 31), include_closing=True)
    assert plain["balanced"] and after["balanced"]
    assert row(plain, "4101")["ec"] == row(full_2024, "4101")["ec"] == D("10000")
    assert "4101" not in {r["code"] for r in after["accounts"] if r["ed"] or r["ec"]}
    assert row(after, "33")["ec"] == D("6000") and plain["grand"]["ed"] == full_2024["grand"]["ed"]
    # 2026: ربح السنين اللي فاتت على 33 مرة واحدة (مفيش تكرار) في الحالتين
    for inc in (False, True):
        res = tb.trial_balance(dt.date(2026, 1, 1), dt.date(2026, 3, 31), include_closing=inc)
        assert res["balanced"] and row(res, "33")["pc"] == D("3000")
        assert all(r["pd"] == r["pc"] == 0 for r in res["accounts"] if r["account_type"] in ("revenue", "expense"))
    # «الربح المتاح» في توزيع الأرباح زي ما هو قبل وبعد الإقفال
    assert {on: partners.available_profit(on)["available"] for on in before} == before


def test_permissions_and_action_password(env):
    db, svc, y = env["db"], env["service"], env["years"]
    perms = PermissionService(db)
    pid = {p["permission_code"]: int(p["id"]) for p in perms.repository.list_permissions()}
    with pytest.raises(BusinessError):                                   # «إقفال السنة» من غير كلمة سر ← مرفوض
        perms.save_role(None, {"role_code": "X", "role_name_ar": "س"},
                        {pid["acc.year_closing.view"]: True, pid["acc.year_closing.close"]: True})
    role = perms.save_role(None, {"role_code": "ACC", "role_name_ar": "المحاسبين"},
                           {pid["acc.year_closing.view"]: True, pid["acc.year_closing.close"]: True},
                           {pid["acc.year_closing.close"]: "9999"})
    UserService(db, hasher=FAST).create_user({"username": "ahmed", "full_name": "أحمد", "role_id": role}, "pw")
    viewer = perms.save_role(None, {"role_code": "VIEW", "role_name_ar": "عرض"}, {pid["acc.year_closing.view"]: True})
    UserService(db, hasher=FAST).create_user({"username": "mona", "full_name": "منى", "role_id": viewer}, "pw")
    SESSION.clear()
    assert AuthService(db).login("mona", "pw").ok
    assert any("مالكش صلاحية" in c["text"] for c in svc.review(y[2024])["blockers"])
    with pytest.raises(PermissionDenied):
        svc.close_year(y[2024])
    SESSION.clear()
    assert AuthService(db).login("ahmed", "pw").ok
    assert svc.needs_password("close") and not svc.needs_password("reopen")
    with pytest.raises(BusinessError, match="غلط"):
        svc.close_year(y[2024], action_password="1111")
    svc.close_year(y[2024], action_password="9999")
    with pytest.raises(PermissionDenied):                                # «إلغاء الإقفال» صلاحية لوحدها
        svc.reopen_year(y[2024], "سبب")
    assert not svc.review(y[2024])["can_reopen"]


# ---- جهازين ---------------------------------------------------------------------------
def test_two_devices_close_same_year(env):
    other = Database(env["db"].settings)
    barrier = threading.Barrier(2)
    results: list[str] = []

    def run(database):
        svc = YearClosingService(database)
        fp = svc.review(env["years"][2024])["fingerprint"]
        barrier.wait()
        try:
            results.append(svc.close_year(env["years"][2024], fp)["closing_no"])
        except BusinessError as exc:
            results.append(str(exc))

    try:
        threads = [threading.Thread(target=run, args=(env["db"],)), threading.Thread(target=run, args=(other,))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
    finally:
        other.close()
    assert sorted(results)[0] == "YC-2024-00001" and "قبل كده" in sorted(results)[1]
    assert env["db"].fetch_value("SELECT count(*) FROM acc.year_end_closings") == 1


def test_other_device_posts_while_screen_open_and_during_closing(env):
    db, svc, y = env["db"], env["service"], env["years"]
    fp = svc.review(y[2024])["fingerprint"]
    je(db, "2024-12-30", [("110101", 5000, 0), ("4101", 0, 5000)])           # جهاز تاني رحّل بعد ما الشاشة فتحت
    with pytest.raises(BusinessError, match="اتغيّرت"):
        svc.close_year(y[2024], fp)
    assert status(db, "2024") == "open"
    fp = svc.review(y[2024])["fingerprint"]                                  # ⟳ تحديث
    # جهاز تاني بيرحّل في نفس اللحظة (ماسك صف السنة FOR SHARE) ← الإقفال بيستنى ← بعده الأرقام اتغيّرت
    other = Database(db.settings)
    out: dict[str, str] = {}
    try:
        with other.atomic() as tx:
            eid = tx.fetch_value("INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES "
                                 "('2024-12-31', %s, 'تاني') RETURNING id", [y[2024]])
            for n, (code, dr, cr) in enumerate((("110101", 100, 0), ("4101", 0, 100)), start=1):
                tx.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit) VALUES "
                           "(%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), %s, %s)", [eid, n, code, dr, cr])
            tx.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])

            def closer():
                try:
                    svc.close_year(y[2024], fp)
                    out["r"] = "closed"
                except BusinessError as exc:
                    out["r"] = str(exc)

            t = threading.Thread(target=closer)
            t.start()
            time.sleep(1)
            assert t.is_alive()                                              # مستني القفل
        t.join(30)
    finally:
        other.close()
    assert "اتغيّرت" in out["r"] and status(db, "2024") == "open"
    made = svc.close_year(y[2024], svc.review(y[2024])["fingerprint"])
    assert made["net_profit"] == D("11100.00")
    with pytest.raises(psycopg.errors.RaiseException, match="مقفولة"):        # الجهاز التاني بعد الإقفال
        je(db, "2024-12-31", [("110101", 1, 0), ("4101", 0, 1)])


# ---- الشاشة والواجهة الرئيسية ----------------------------------------------------------
def make_screen(env, monkeypatch, **kw):
    from app.ui.screens import year_closing_screen as ys

    screen = ys.YearClosingScreen(env["service"], **kw)
    return screen, ys


def test_screen_close_and_reopen(env, monkeypatch):
    screen, ys = make_screen(env, monkeypatch)
    y = env["years"]
    assert screen.current_year_id() == y[2024]                              # أقدم سنة مفتوحة
    assert screen.net_value.text() == "6,000.00" and screen.revenue_value.text() == "10,000.00"
    assert screen.after_value.text() == "6,000.00" and screen.close_button.isEnabled()
    assert not screen.reopen_button.isEnabled() and screen.lock_banner.isHidden()
    assert screen.ready_label.text().startswith("✔ جاهز")
    kinds = [f.property("kind") for f in screen.check_rows]
    assert "no" not in kinds and kinds.count("ok") >= 6
    monkeypatch.setattr(ys.CloseYearDialog, "exec", lambda self: True)
    screen.close_year()
    assert status(env["db"], "2024") == "closed" and "YC-2024-00001" in env["shown"][-1]
    assert not screen.lock_banner.isHidden() and "YC-2024-00001" in screen.lock_text.text()
    assert screen.reopen_button.isEnabled() and not screen.close_button.isEnabled()
    assert screen.year_combo.currentText().startswith("2024 — مقفولة")
    monkeypatch.setattr(ys.ReopenYearDialog, "exec", lambda self: True)
    monkeypatch.setattr(ys.ReopenYearDialog, "reason", lambda self: "مراجعة")
    screen.reopen_year()
    assert status(env["db"], "2024") == "open" and "اتلغى" in env["shown"][-1]
    screen.close()


def test_screen_blockers_and_stale_numbers(env, monkeypatch):
    db = env["db"]
    screen, ys = make_screen(env, monkeypatch, year_id=env["years"][2025])
    assert not screen.close_button.isEnabled() and screen.ready_label.text().startswith("✖")
    assert any(f.property("kind") == "no" for f in screen.check_rows)
    screen.year_combo.setCurrentIndex(screen.year_combo.findData(env["years"][2024]))
    assert screen.close_button.isEnabled()
    je(db, "2024-12-30", [("110101", 100, 0), ("4101", 0, 100)])              # جهاز تاني بعد ما الشاشة فتحت
    monkeypatch.setattr(ys.CloseYearDialog, "exec", lambda self: True)
    screen.close_year()
    assert "اتغيّرت" in env["shown"][-1] and status(db, "2024") == "open"
    assert screen.net_value.text() == "6,100.00"                              # اتحدّثت لوحدها
    screen.close_year()
    assert status(db, "2024") == "closed"
    dialog = ys.ClosingEntryDialog(screen._review, screen)
    assert dialog.findChild(ys.QLabel, "sectionTitle").text().endswith("✔ متوازن")
    screen.close()


def test_main_window_alert_and_badge(env, monkeypatch):
    from app.ui import main_window as mw

    class FakeAuth:
        def logout(self):
            SESSION.clear()

    opened: list[str] = []

    def factory():
        opened.append("x")
        return QWidget()

    window = mw.MainWindow(FakeAuth(), factories={"year_closing": factory}, photo_provider=lambda: None,
                           alert_provider=lambda: env["service"].home_alert())
    alert = window.home_page
    assert not alert.alert.isHidden() and "السنة 2024 خلصت" in alert.alert_text.text()
    window.show_popup("acc")
    assert window._popup_buttons["year_closing"].text().endswith("⚠!")
    alert.alert_button.click()
    assert opened == ["x"]
    for code in (2024, 2025):
        env["service"].close_year(env["years"][code])
    window.refresh_alerts()
    assert alert.alert.isHidden() and window._badges == {}
    window.close_popup()
    for w in list(window.open_windows.values()):
        w.close()
    window.deleteLater()


def test_unfinished_opening_blocks_year_end(env):
    from app.services.opening_balance_service import OpeningBalanceService
    db, close, year = env["db"], env["service"], env["years"][2024]
    db.execute("UPDATE acc.opening_balances SET balance_date='2024-01-01'")
    ob = OpeningBalanceService(db)
    assert close.review(year)["ready"]
    ob.save(None, [{"account_id": ob.section_rows("trs")[0]["account_id"], "debit": 1000}])
    with db.atomic() as tx:
        cid = tx.fetch_value("SELECT id FROM party.customers WHERE code='0'")
        ob.set_party_balance(tx, "customer", cid, 5000, 0, 0, 0)
    assert not close.review(year)["ready"]
    with pytest.raises(BusinessError, match="الأرصدة الافتتاحية"):
        close.close_year(year)
    ob.post()
    assert close.review(year)["ready"]


@pytest.mark.parametrize("action", ["close", "reopen"])
@pytest.mark.parametrize("change", ["move", "disabled"])
def test_sec01_password_after_group_change(env, action, change):
    db, svc, year = env["db"], env["service"], env["years"][2024]
    if action == "reopen":
        svc.close_year(year)
    perms = PermissionService(db)
    ids = {p["permission_code"]: p["id"] for p in perms.repository.list_permissions()}
    view, pid = ids["acc.year_closing.view"], ids["acc.year_closing." + action]
    old = perms.save_role(None, {"role_code": "OLD", "role_name_ar": "قديم"},
                          {view: True, pid: True}, {pid: "challenge"})
    new = perms.save_role(None, {"role_code": "NEW", "role_name_ar": "جديد"}, {view: True})
    uid = UserService(db, hasher=FAST).create_user({"username": "clerk", "role_id": old}, "pw")
    perms.repository.set_user_permission(uid, pid, True)
    perms.repository.set_user_permission(uid, view, True)
    assert AuthService(db).login("clerk", "pw").ok and svc.needs_password(action)
    other = Database(db.settings)
    try:
        if change == "move":
            other.execute("UPDATE sec.app_users SET role_id=%s WHERE id=%s", [new, uid])
        else:
            other.execute("UPDATE sec.roles SET is_active=false WHERE id=%s", [old])
    finally:
        other.close()

    def execute(password=None):
        if action == "close":
            svc.close_year(year, action_password=password)
        else:
            svc.reopen_year(year, "سبب", action_password=password)

    with pytest.raises(PermissionDenied):
        execute()
    assert AuthService(db).login("clerk", "pw").ok
    with pytest.raises(PermissionDenied):
        execute()
    with pytest.raises(PermissionDenied):
        execute("challenge")
    assert db.fetch_value("SELECT count(*) FROM acc.year_end_closings WHERE status='closed'") == int(action == "reopen")
    perms.repository.set_user_permission_password(uid, pid, FAST.hash("personal"))
    assert svc.needs_password(action)
    with pytest.raises(BusinessError, match="غلط"):
        execute("challenge")
    execute("personal")
    assert db.fetch_value("SELECT count(*) FROM acc.year_end_closings WHERE status='closed'") == int(action == "close")


def test_sec01_challenge_removed_without_changing_role(env):
    db, svc, year = env["db"], env["service"], env["years"][2024]
    perms = PermissionService(db)
    ids = {p["permission_code"]: p["id"] for p in perms.repository.list_permissions()}
    pid = ids["acc.year_closing.close"]
    role = perms.save_role(None, {"role_code": "LOCK", "role_name_ar": "إقفال"},
                           {ids["acc.year_closing.view"]: True, pid: True}, {pid: "secret"})
    uid = UserService(db, hasher=FAST).create_user({"username": "closer", "role_id": role}, "pw")
    perms.repository.set_user_permission(uid, pid, True)
    assert AuthService(db).login("closer", "pw").ok
    other = Database(db.settings)
    try:
        other.execute("UPDATE sec.role_permissions SET allowed=false, action_password_hash=NULL "
                      "WHERE role_id=%s AND permission_id=%s", [role, pid])
    finally:
        other.close()
    with pytest.raises(PermissionDenied):
        svc.close_year(year)
    assert not SESSION.is_authenticated
    assert not db.fetch_value("SELECT count(*) FROM acc.year_end_closings")
