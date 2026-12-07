"""اختبارات «الإهلاك» (المرحلة 10ب — البند التاني، سكريبت 0063): الحماية في القاعدة · الـ Service · جهازين · الشاشة."""

from __future__ import annotations

import datetime as dt
import threading
from decimal import Decimal

import psycopg
import pytest

from app.database import migrator

D_ = Decimal


# ---- القاعدة -------------------------------------------------------------------------------------------
@pytest.fixture()
def db(temp_db):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2026', '2026-01-01', '2026-12-31')")
    return temp_db


def _asset(db, seq=1, **kw):
    """أصل قديم «متسجّل في الأرصدة الافتتاحية» مرحّل (من غير قيد) — أسهل أصل مرحّل للاختبار."""
    cat = db.fetch_one("SELECT id FROM acc.asset_categories WHERE seq = 1")["id"]
    row = dict(seq=seq, name_ar=f"أصل {seq}", category_id=cat, acquisition_kind="opening",
               purchase_date=dt.date(2025, 7, 1), depreciation_start=dt.date(2025, 7, 1), cost=D_("12000"),
               salvage_value=D_("0"), life_years=D_("1"), opening_accum=D_("6000"), total_amount=D_("12000"),
               opening_registered=True)
    row.update(kw)
    cols = ", ".join(row)
    aid = db.fetch_value(f"INSERT INTO acc.fixed_assets ({cols}) VALUES ({', '.join(['%s'] * len(row))}) "
                         "RETURNING id", list(row.values()))
    db.execute("UPDATE acc.fixed_assets SET status = 'posted' WHERE id = %s", [aid])
    return aid


def _accounts(db, aid):
    return db.fetch_one("SELECT c.id AS category_id, c.expense_account_id, c.accum_account_id FROM acc.fixed_assets f "
                        "JOIN acc.asset_categories c ON c.id = f.category_id WHERE f.id = %s", [aid])


def _run(db, period):
    return db.fetch_one("INSERT INTO acc.depreciation_runs (period, entry_date, fiscal_year_id, doc_no) "
                        "VALUES (%s, %s, (SELECT id FROM core.fiscal_years LIMIT 1), 'x') "
                        "RETURNING id, doc_no, entry_date, row_version", [period, period])


def _line(ex, run_id, aid, period, amount, row_no, kind="depr"):
    a = _accounts(ex, aid)
    ex.execute("INSERT INTO acc.depreciation_lines (run_id, asset_id, category_id, period, kind, row_no, amount, "
               "expense_account_id, accum_account_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
               [run_id, aid, a["category_id"], period, kind, row_no, amount, a["expense_account_id"],
                a["accum_account_id"]])


def _fill(db, run_id, items):
    """سطور + الإجماليات في transaction واحدة (الفحص المؤجّل آخرها)."""
    with db.atomic() as tx:
        for aid, period, amount, row_no, kind in items:
            _line(tx, run_id, aid, period, amount, row_no, kind)
        n = len({i[0] for i in items if i[4] == "depr"})
        tx.execute("UPDATE acc.depreciation_runs SET asset_count = %s, total_amount = %s WHERE id = %s",
                   [n, sum((i[2] for i in items), D_("0")), run_id])


def test_runs_numbering_order_and_guards(db):
    aid = _asset(db)
    r1 = _run(db, dt.date(2026, 1, 15))
    assert r1["doc_no"] == "DEP-2026-00001" and r1["entry_date"] == dt.date(2026, 1, 31)
    assert db.fetch_value("SELECT period FROM acc.depreciation_runs WHERE id = %s", [r1["id"]]) == dt.date(2026, 1, 1)
    with pytest.raises(psycopg.errors.RaiseException, match="لسه مااترحّلتش"):
        _run(db, dt.date(2026, 2, 1))                          # مسودة واحدة بس
    _fill(db, r1["id"], [(aid, dt.date(2026, 1, 1), D_("1000"), 0, "depr")])
    # الإجماليات لازم = السطور
    with pytest.raises(psycopg.errors.RaiseException, match="مش زي السطور"):
        db.execute("UPDATE acc.depreciation_runs SET total_amount = 5 WHERE id = %s", [r1["id"]])
    # الترحيل من غير قيد ← ممنوع (الفحص المؤجّل)
    with pytest.raises(psycopg.errors.RaiseException, match="من غير قيد"):
        db.execute("UPDATE acc.depreciation_runs SET status = 'posted' WHERE id = %s", [r1["id"]])
    # مسح المسودة ← الرقم بيرجع للجاية
    db.execute("DELETE FROM acc.depreciation_runs WHERE id = %s", [r1["id"]])
    assert db.fetch_value("SELECT count(*) FROM acc.depreciation_lines") == 0
    r1 = _run(db, dt.date(2026, 1, 1))
    assert r1["doc_no"] == "DEP-2026-00001"
    assert db.fetch_value("SELECT count(*) FROM acc.depreciation_free_numbers") == 0
    # شهر بصفر (مفيش إهلاك) بيترحّل من غير قيد
    db.execute("UPDATE acc.depreciation_runs SET status = 'posted' WHERE id = %s", [r1["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="بالترتيب"):
        _run(db, dt.date(2026, 3, 1))
    with pytest.raises(psycopg.errors.RaiseException, match="بالترتيب"):
        _run(db, dt.date(2026, 1, 1))                          # (والـ unique على الشهر ورا ده لو جهازين)
    r2 = _run(db, dt.date(2026, 2, 1))
    assert r2["doc_no"] == "DEP-2026-00002"
    with pytest.raises(psycopg.errors.RaiseException, match="مرحّل — مايتمسحش"):
        db.execute("DELETE FROM acc.depreciation_runs WHERE id = %s", [r1["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="ثابتين"):
        db.execute("UPDATE acc.depreciation_runs SET doc_no = 'DEP-X' WHERE id = %s", [r2["id"]])
    with pytest.raises(psycopg.errors.RaiseException, match="لآخر شهر بس"):
        db.execute("UPDATE acc.depreciation_runs SET status = 'draft' WHERE id = %s", [r1["id"]])
    # مسح المسودة وإضافتها تاني ← نفس الرقم · ومسودة الإهلاك بتمنع قفل السنة
    db.execute("DELETE FROM acc.depreciation_runs WHERE id = %s", [r2["id"]])
    assert _run(db, dt.date(2026, 2, 1))["doc_no"] == "DEP-2026-00002"
    with pytest.raises(psycopg.errors.RaiseException, match="وإهلاك"):
        db.execute("UPDATE core.fiscal_years SET end_date = '2026-01-31' WHERE year_code = '2026'")
    assert "acc.depreciation_runs" in db.fetch_value(
        "SELECT prosrc FROM pg_proc WHERE proname = 'fiscal_years_voucher_guard'")       # والقفل وفيها مسودة
    idx = {r["indexdef"] for r in db.fetch_all(
        "SELECT indexdef FROM pg_indexes WHERE tablename IN ('depreciation_runs', 'depreciation_lines')")}
    for col in ("fiscal_year_id", "created_by", "posted_by", "run_id", "category_id", "expense_account_id",
                "accum_account_id", "asset_id"):
        assert any(f"({col}" in d for d in idx), col


def test_lines_guards(db):
    aid = _asset(db)
    other = _asset(db, seq=2)
    run = _run(db, dt.date(2026, 3, 1))["id"]
    with pytest.raises(psycopg.errors.RaiseException, match="بعد شهر المستند"):
        _fill(db, run, [(aid, dt.date(2026, 4, 1), D_("100"), 0, "depr")])
    with pytest.raises(psycopg.errors.RaiseException, match="بيبدأ من"):
        _fill(db, run, [(aid, dt.date(2025, 12, 1), D_("100"), 0, "depr")])   # قبل أول سنة (القديم)
    # المجموع + مجمع أول المدة (6000) ≤ 12000
    with pytest.raises(psycopg.errors.RaiseException, match="هيعدّي"):
        _fill(db, run, [(aid, dt.date(2026, 1, 1), D_("4000"), 0, "depr"),
                        (aid, dt.date(2026, 2, 1), D_("2000.01"), 1, "depr")])
    # نفس الأصل لنفس الشهر مرتين / نفس صف الجدول مرتين
    with pytest.raises(psycopg.errors.UniqueViolation):
        _fill(db, run, [(aid, dt.date(2026, 1, 1), D_("1000"), 0, "depr"),
                        (aid, dt.date(2026, 1, 1), D_("1000"), 1, "depr")])
    with pytest.raises(psycopg.errors.UniqueViolation):
        _fill(db, run, [(aid, dt.date(2026, 1, 1), D_("1000"), 0, "depr"),
                        (aid, dt.date(2026, 2, 1), D_("1000"), 0, "depr")])
    with pytest.raises(psycopg.errors.CheckViolation):
        _fill(db, run, [(aid, dt.date(2026, 1, 1), D_("5"), None, "frozen")])
    # الموقوف ← «frozen» بصفر بس
    db.execute("UPDATE acc.fixed_assets SET depreciation_frozen = true WHERE id = %s", [other])
    with pytest.raises(psycopg.errors.RaiseException, match="موقوف"):
        _fill(db, run, [(other, dt.date(2026, 1, 1), D_("1000"), 0, "depr")])
    _fill(db, run, [(aid, dt.date(2026, 1, 1), D_("1000"), 0, "depr"), (aid, dt.date(2026, 2, 1), D_("1000"), 1, "depr"),
                    (other, dt.date(2026, 3, 1), D_("0"), None, "frozen")])
    assert db.fetch_one("SELECT asset_count, total_amount FROM acc.depreciation_runs WHERE id = %s", [run]) == {
        "asset_count": 1, "total_amount": D_("2000.00")}
    with pytest.raises(psycopg.errors.RaiseException, match="مابتتعدّلش"):
        db.execute("UPDATE acc.depreciation_lines SET amount = 5 WHERE asset_id = %s AND kind = 'depr' "
                   "AND row_no = 0", [aid])
    # المسودة (الأصل) مابتتهلكش
    draft = db.fetch_value("INSERT INTO acc.fixed_assets (seq, name_ar, category_id, acquisition_kind, purchase_date, "
                           "depreciation_start, cost, life_years, total_amount, entry_date, fiscal_year_id) "
                           "SELECT 3, 'مسودة', id, 'opening', '2025-01-01', '2025-01-01', 1000, 1, 1000, '2026-01-01', "
                           "(SELECT id FROM core.fiscal_years LIMIT 1) FROM acc.asset_categories WHERE seq = 1 "
                           "RETURNING id")
    run2 = db.fetch_value("SELECT id FROM acc.depreciation_runs")
    with pytest.raises(psycopg.errors.RaiseException, match="مسودة — مابيتهلكش"):
        _fill(db, run2, [(draft, dt.date(2026, 1, 1), D_("10"), 2, "depr")])
    # الأصل اتوقف بعد المسودة ← الترحيل بيرفض («الأرقام اتغيّرت»)
    db.execute("UPDATE acc.fixed_assets SET depreciation_frozen = true WHERE id = %s", [aid])
    with pytest.raises(psycopg.errors.RaiseException, match="الأرقام اتغيّرت"):
        db.execute("UPDATE acc.depreciation_runs SET status = 'posted' WHERE id = %s", [run])


# ---- الـ Service ---------------------------------------------------------------------------------------
from app.database.db import Database  # noqa: E402
from app.security.session import SESSION  # noqa: E402
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService  # noqa: E402
from app.services.depreciation_service import DepreciationService, asset_rows  # noqa: E402
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied  # noqa: E402
from app.services.fixed_asset_service import FixedAssetService  # noqa: E402
from app.services.permissions_sync_service import PermissionsSyncService  # noqa: E402

PERM = "acc.depreciation"
M = dt.date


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
    group = db.fetch_value("SELECT id FROM party.supplier_groups ORDER BY id LIMIT 1")
    sup = db.fetch_value("INSERT INTO party.suppliers (seq, name_ar, group_id, currency_code) "
                         "VALUES (1, 'شركة الحاسب', %s, 'EGP') RETURNING id", [group])
    yield {"db": db, "svc": DepreciationService(db), "fa": FixedAssetService(db), "sup": sup}
    SESSION.clear()


def add_asset(env, name, *, kind="credit", post=True, **kw):
    db = env["db"]
    data = {"name_ar": name, "category_id": db.fetch_value("SELECT id FROM acc.asset_categories WHERE seq = 1"),
            "acquisition_kind": kind, "purchase_date": M(2026, 3, 15), "depreciation_start": M(2026, 3, 15),
            "cost": "38000", "salvage_value": "2000", "life_years": "3", "method": "straight",
            "supplier_id": env["sup"]}
    if kind == "opening":
        data.update(purchase_date=M(2025, 1, 10), depreciation_start=M(2025, 1, 10), cost="42000",
                    opening_registered=True)
    data.update(kw)
    return env["fa"].save_draft(None, data, post=post)


def lines_of(db, run_id):
    return [(r["code"], r["period"], r["kind"], r["row_no"], r["amount"]) for r in db.fetch_all(
        "SELECT f.code, l.period, l.kind, l.row_no, l.amount FROM acc.depreciation_lines l "
        "JOIN acc.fixed_assets f ON f.id = l.asset_id WHERE l.run_id = %s ORDER BY f.seq, l.period", [run_id])]


def entry_of(db, run_id):
    return [(r["code"], r["debit"], r["credit"]) for r in db.fetch_all(
        "SELECT a.code, l.debit, l.credit FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
        "JOIN acc.accounts a ON a.id = l.account_id WHERE e.source_type = 'depreciation' AND e.source_id = %s "
        "ORDER BY l.line_no", [run_id])]


def ver(svc, run_id):
    return svc.get_run(run_id)["row_version"]


def save_post(svc, period):
    run = svc.save_draft(period)
    svc.post(run, ver(svc, run))
    return run


def clerk(db, *actions):
    admin_id = db.fetch_value("SELECT id FROM sec.app_users WHERE username = %s", [DEFAULT_ADMIN_USERNAME])
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {f"{PERM}.{a}" for a in actions})


def test_service_flow(env):
    db, svc, fa = env["db"], env["svc"], env["fa"]
    a = add_asset(env, "لابتوب")                                   # مارس 2026 — 1000 في الشهر
    b = add_asset(env, "سيرفر قديم", kind="opening")               # قديم: بيكمّل من يناير 2026
    draft_asset = add_asset(env, "شاشة", post=False)
    assert svc.next_period() == M(2026, 1, 1)
    state = svc.month_state(M(2026, 1, 1))
    assert state["allowed_new"] and state["run"] is None and [r["code"] for r in state["rows"]] == ["AST-002"]
    reasons = {s["asset"]["code"]: s["reason"] for s in state["skipped"]}
    assert "مارس 2026" in reasons["AST-001"] and "مسودة" in reasons["AST-003"]
    jan = svc.save_draft(M(2026, 1, 20))
    run = svc.get_run(jan)
    assert run["doc_no"] == "DEP-2026-00001" and run["status"] == "draft" and run["entry_date"] == M(2026, 1, 31)
    monthly = asset_rows(db.fetch_one("SELECT f.*, c.name_ar AS category_name FROM acc.fixed_assets f JOIN "
                                      "acc.asset_categories c ON c.id = f.category_id WHERE f.id = %s", [b]),
                         M(2026, 1, 1))[0]["amount"]
    assert lines_of(db, jan) == [("AST-002", M(2026, 1, 1), "depr", 0, monthly)]
    # ترتيب: مسودة واحدة · مينفعش شهر بعد الجاي
    with pytest.raises(BusinessError, match="لسه مااترحّلتش"):
        svc.save_draft(M(2026, 2, 1))
    assert svc.post(jan, ver(svc, jan)) == "DEP-2026-00001"
    assert entry_of(db, jan) == [("5211", monthly, D_("0")), ("120902", D_("0"), monthly)]
    with pytest.raises(BusinessError, match="بالترتيب"):
        svc.save_draft(M(2026, 3, 1))
    save_post(svc, M(2026, 2, 1))
    # أصل اتسجّل متأخر (بداية إهلاكه يناير — اترحّل بعد ما فبراير اترحّل) ← يناير + فبراير + مارس مع مارس
    c = add_asset(env, "طابعة", purchase_date=M(2026, 1, 20), depreciation_start=M(2026, 1, 20), cost="3600",
                  salvage_value="0", life_years="1")
    state = svc.month_state(M(2026, 3, 1))
    late = next(r for r in state["rows"] if r["code"] == "AST-004")
    assert late["months"] == [M(2026, 1, 1), M(2026, 2, 1), M(2026, 3, 1)] and late["amount"] == D_("900")
    mar = save_post(svc, M(2026, 3, 1))
    assert [ln for ln in lines_of(db, mar) if ln[0] in ("AST-001", "AST-004")] == [
        ("AST-001", M(2026, 3, 1), "depr", 0, D_("1000.00")),
        ("AST-004", M(2026, 1, 1), "depr", 0, D_("300.00")), ("AST-004", M(2026, 2, 1), "depr", 1, D_("300.00")),
        ("AST-004", M(2026, 3, 1), "depr", 2, D_("300.00"))]
    run = svc.get_run(mar)
    assert run["asset_count"] == 3 and run["total_amount"] == D_("1900") + monthly
    assert entry_of(db, mar) == [("5211", run["total_amount"], D_("0")), ("120902", D_("0"), run["total_amount"])]
    # الموقوف: أبريل بيتخطّى ومايو بيكمّل من الصف التاني (العمر بيطول)
    rec = fa.get_asset(a)
    fa.save_admin(a, {**FixedAssetService.record_data(rec), "depreciation_frozen": True}, rec["row_version"])
    apr = save_post(svc, M(2026, 4, 1))
    assert ("AST-001", M(2026, 4, 1), "frozen", None, D_("0.00")) in lines_of(db, apr)
    state = svc.month_state(M(2026, 4, 1))
    assert any(s.get("frozen") and s["asset"]["code"] == "AST-001" for s in state["skipped"])
    rec = fa.get_asset(a)
    fa.save_admin(a, {**FixedAssetService.record_data(rec), "depreciation_frozen": False}, rec["row_version"])
    may = save_post(svc, M(2026, 5, 1))
    assert ("AST-001", M(2026, 5, 1), "depr", 1, D_("1000.00")) in lines_of(db, may)
    # إلغاء ترحيل الأصل نفسه ممنوع وعليه إهلاك مرحّل (البرنامج والقاعدة)
    with pytest.raises(BusinessError, match="عليه إهلاك مرحّل لحد مايو 2026"):
        fa.unpost(a, fa.get_asset(a)["row_version"])
    with pytest.raises(psycopg.errors.RaiseException, match="عليه إهلاك مرحّل"):
        db.execute("UPDATE acc.fixed_assets SET status = 'draft' WHERE id = %s", [a])
    # كارت «مجمع الإهلاك» في السجل
    info = fa.side_info(FixedAssetService.record_data(fa.get_asset(a)), posted=True, asset_id=a)
    assert info["accumulated"] == D_("2000.00") and info["months_left"] == 34
    # مسودة يونيو ← أصل اتوقف من جهاز تاني ← الترحيل بيرفض ← إعادة حساب ← يترحّل
    jun = svc.save_draft(M(2026, 6, 1))
    rec = fa.get_asset(c)
    fa.save_admin(c, {**FixedAssetService.record_data(rec), "depreciation_frozen": True}, rec["row_version"])
    assert "الأرقام اتغيّرت" in svc.month_state(M(2026, 6, 1))["message"]
    with pytest.raises(BusinessError, match="الأرقام اتغيّرت"):
        svc.post(jun, ver(svc, jun))
    svc.recalculate(jun, ver(svc, jun))
    assert ("AST-004", M(2026, 6, 1), "frozen", None, D_("0.00")) in lines_of(db, jun)
    assert svc.month_state(M(2026, 6, 1))["message"] == ""
    svc.post(jun, ver(svc, jun))
    # إلغاء الترحيل لآخر شهر بس · المسودة بتتمسح ورقمها بيرجع
    with pytest.raises(BusinessError, match="لآخر شهر بس"):
        svc.unpost(may, ver(svc, may))
    svc.unpost(jun, ver(svc, jun))
    assert svc.get_run(jun)["status"] == "draft" and entry_of(db, jun) == []
    with pytest.raises(BusinessError, match="لآخر شهر بس"):
        svc.unpost(may, ver(svc, may))
    svc.delete_draft(jun, ver(svc, jun))
    assert svc.get_run(jun) is None
    jun2 = svc.save_draft(M(2026, 6, 1))
    assert svc.get_run(jun2)["doc_no"] == "DEP-2026-00006"
    # row_version
    old = ver(svc, jun2)
    svc.recalculate(jun2, old)
    with pytest.raises(ConcurrentEditError):
        svc.post(jun2, old)
    # الصلاحيات
    clerk(db, "view", "create", "save")
    with pytest.raises(PermissionDenied):
        svc.post(jun2, ver(svc, jun2))
    with pytest.raises(PermissionDenied):
        svc.delete_draft(jun2, ver(svc, jun2))
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity = 'acc.depreciation_runs'") >= 14
    assert draft_asset


def test_two_devices_post_same_month(env):
    db = env["db"]
    add_asset(env, "لابتوب", purchase_date=M(2026, 1, 5), depreciation_start=M(2026, 1, 5))
    s1, s2 = env["svc"], DepreciationService(Database(db.settings))
    try:
        # الاتنين بيحفظوا نفس الشهر في نفس اللحظة ← مسودة واحدة بس
        done: dict[str, object] = {}

        def run(name, fn):
            try:
                done[name] = fn()
            except Exception as exc:  # noqa: BLE001
                done[name] = exc

        threads = [threading.Thread(target=run, args=(n, lambda s=s: s.save_draft(M(2026, 1, 1))))
                   for n, s in (("x", s1), ("y", s2))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        ok = [v for v in done.values() if isinstance(v, int)]
        bad = [v for v in done.values() if isinstance(v, Exception)]
        assert len(ok) == 1 and len(bad) == 1 and isinstance(bad[0], BusinessError), done
        run_id = ok[0]
        assert db.fetch_value("SELECT count(*) FROM acc.depreciation_runs") == 1
        # الاتنين فاتحين نفس المسودة ودوسوا «ترحيل» في نفس اللحظة ← واحد بس بيرحّل
        v = ver(s1, run_id)
        done.clear()
        threads = [threading.Thread(target=run, args=(n, lambda s=s: s.post(run_id, v)))
                   for n, s in (("x", s1), ("y", s2))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        assert sorted(type(v).__name__ for v in done.values()) == ["ConcurrentEditError", "str"], done
        assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type = 'depreciation'") == 1
        assert db.fetch_value("SELECT count(*) FROM acc.depreciation_lines") == 1
        # جهاز تاني رحّل الشهر ← «حفظ مسودة» لنفس الشهر من الجهاز الأول ← رسالة ومفيش تكرار
        with pytest.raises(BusinessError):
            s2.save_draft(M(2026, 1, 1))
        # جهاز بيحفظ فبراير وجهاز تاني بيوقف الأصل في نفس الوقت ← الترحيل بيرفض لحد إعادة الحساب
        feb = s1.save_draft(M(2026, 2, 1))
        fa2 = FixedAssetService(s2.db)
        rec = fa2.get_asset(db.fetch_value("SELECT id FROM acc.fixed_assets"))
        fa2.save_admin(rec["id"], {**FixedAssetService.record_data(rec), "depreciation_frozen": True},
                       rec["row_version"])
        with pytest.raises(BusinessError, match="الأرقام اتغيّرت"):
            s1.post(feb, ver(s1, feb))
    finally:
        s2.db.close()


def test_registry():
    from app.services import permission_registry as reg

    t = reg.find_target("acc", "depreciation")
    assert t.name_ar == "الإهلاك" and t.actions == ("view", "create", "save", "delete", "post", "unpost", "export")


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
    env.update(app=app, shown=shown)
    return env


def make_screen(db):
    from app.ui.screens.depreciation_screen import DepreciationScreen

    return DepreciationScreen(DepreciationService(db))


def test_screen_flow(ui):
    db, shown = ui["db"], ui["shown"]
    add_asset(ui, "لابتوب", purchase_date=M(2026, 1, 5), depreciation_start=M(2026, 1, 5))
    add_asset(ui, "شاشة", post=False)
    screen = make_screen(db)
    assert screen.period == M(2026, 1, 1) and screen.run is None
    assert screen.asset_table.rowCount() == 2                                 # أصل داخل + مسودة مش داخلة
    assert "مسودة" in screen.asset_table.item(1, 3).text()
    assert screen.draft_button.isEnabled() and not screen.post_button.isEnabled()
    assert screen.entry_table.rowCount() == 3 and "5211" == screen.entry_table.item(0, 0).text()
    assert screen.total_value.text() == "1,000.00" and screen.side["status"].text().startswith("جديد")
    screen.save_draft()
    assert "DEP-2026-00001" in shown[-1] and screen.run["status"] == "draft"
    assert screen.post_button.isEnabled() and screen.delete_draft_button.isEnabled()
    assert "📝" in screen.month_combo.currentText()
    screen.post_run()
    assert "اترحّل" in shown[-1] and screen.run["status"] == "posted" and screen.unpost_button.isEnabled()
    assert "✔" in screen.month_combo.currentText() and "DEP-2026-00001" in screen.entry_info.text()
    # الشهر الجاي ⏳ · وشهر بعده مش متاح
    assert "⏳" in screen.month_combo.itemText(screen.month_index(M(2026, 2, 1)))
    screen.select_month(M(2026, 4, 1))
    assert not screen.draft_button.isEnabled() and "بالترتيب" in screen.message_label.text()
    screen.select_month(M(2026, 2, 1))
    screen.save_draft()
    # جهاز تاني وقّف الأصل بعد الحفظ ← «إعادة حساب»
    fa = ui["fa"]
    rec = fa.get_asset(db.fetch_value("SELECT id FROM acc.fixed_assets WHERE seq = 1"))
    fa.save_admin(rec["id"], {**FixedAssetService.record_data(rec), "depreciation_frozen": True}, rec["row_version"])
    screen.reload()
    assert "الأرقام اتغيّرت" in screen.message_label.text() and not screen.post_button.isEnabled()
    screen.recalculate()
    assert screen.post_button.isEnabled() and screen.total_value.text() == "0.00"
    screen.delete_run()
    assert screen.run is None and screen.draft_button.isEnabled()
    # يناير: إلغاء الترحيل
    screen.select_month(M(2026, 1, 1))
    screen.unpost_run()
    assert screen.run["status"] == "draft"
    screen.deleteLater()


def test_screen_registry():
    from app.ui.screen_registry import SCREEN_FACTORIES

    assert "depreciation" in SCREEN_FACTORIES


def test_register_schedule_tab_and_card(ui):
    """«سجل الأصول الثابتة»: تبويب «📉 جدول الإهلاك» بيبيّن الشهور المرحّلة ✔ ورقم قيدها · كارت المجمع · إلغاء الترحيل."""
    from app.ui.screens.fixed_assets_screen import FixedAssetsScreen

    db, svc, shown = ui["db"], ui["svc"], ui["shown"]
    aid = add_asset(ui, "لابتوب", purchase_date=M(2026, 1, 5), depreciation_start=M(2026, 1, 5))
    save_post(svc, M(2026, 1, 1))
    rec = ui["fa"].get_asset(aid)
    ui["fa"].save_admin(aid, {**FixedAssetService.record_data(rec), "depreciation_frozen": True}, rec["row_version"])
    save_post(svc, M(2026, 2, 1))                                             # فبراير اتخطّى
    rec = ui["fa"].get_asset(aid)
    ui["fa"].save_admin(aid, {**FixedAssetService.record_data(rec), "depreciation_frozen": False}, rec["row_version"])
    save_post(svc, M(2026, 3, 1))
    svc.save_draft(M(2026, 4, 1))
    screen = FixedAssetsScreen(FixedAssetService(db))
    screen.load(aid)
    screen._refresh_side()
    t = screen.sched_table
    assert t.horizontalHeaderItem(5).text() == "الترحيل"
    states = [(t.item(r, 0).text(), t.item(r, 1).text(), t.item(r, 5).text()) for r in range(5)]
    assert states == [("01/2026", "1", "✔ DEP-2026-00001"), ("02/2026", "—", "⏸ موقوف — اتخطّى"),
                      ("03/2026", "2", "✔ DEP-2026-00003"), ("04/2026", "3", "📝 مسودة DEP-2026-00004"),
                      ("05/2026", "4", "لسه")]
    assert t.rowCount() == 37                                                 # 36 شهر + الشهر اللي اتخطّى
    assert screen.kpi_values["accum"].text().replace("⁦", "").replace("⁩", "") == "2,000.00"
    screen.unpost_asset()
    assert "عليه إهلاك مرحّل" in shown[-1] and screen.current_record["status"] == "posted"
    screen.deleteLater()
