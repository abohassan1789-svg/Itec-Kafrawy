"""اختبارات «بيع / استبعاد الأصول» (المرحلة 10ب — البند التالت، سكريبت 0064): الحماية في القاعدة · الـ Service ·
جهازين (نفس الأصل · البيع مع ترحيل الإهلاك في نفس اللحظة) · الشاشة · تبويب السجل."""

from __future__ import annotations

import datetime as dt
import threading
from decimal import Decimal

import psycopg
import pytest

from app.database import migrator
from app.database.db import Database
from app.security.session import SESSION
from app.services.asset_disposal_service import AssetDisposalService
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.depreciation_service import DepreciationService
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied
from app.services.fixed_asset_service import FixedAssetService
from app.services.permissions_sync_service import PermissionsSyncService

D_ = Decimal
M = dt.date
PERM = "acc.asset_disposals"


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
    cgroup = db.fetch_value("SELECT id FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
    cust = db.fetch_value("INSERT INTO party.customers (code, name_ar, group_id, currency_code, credit_limit) "
                          "VALUES ('1', 'شركة الأمل', %s, 'EGP', 1000) RETURNING id", [cgroup])
    yield {"db": db, "svc": AssetDisposalService(db), "dep": DepreciationService(db), "fa": FixedAssetService(db),
           "sup": sup, "cust": cust, "trs": db.fetch_value("SELECT id FROM cash.treasuries WHERE code = 'TRS-001'"),
           "cash_cust": db.fetch_value("SELECT id FROM party.customers WHERE is_system")}
    SESSION.clear()


def add_asset(env, name, *, post=True, **kw):
    """أصل آجل على المورد: مارس 2026 · 38000 − خردة 2000 على 3 سنين = 1000 في الشهر."""
    data = {"name_ar": name, "category_id": env["db"].fetch_value("SELECT id FROM acc.asset_categories WHERE seq = 1"),
            "acquisition_kind": "credit", "purchase_date": M(2026, 3, 15), "depreciation_start": M(2026, 3, 15),
            "cost": "38000", "salvage_value": "2000", "life_years": "3", "method": "straight",
            "supplier_id": env["sup"]}
    data.update(kw)
    return env["fa"].save_draft(None, data, post=post)


def run_ver(dep, run_id):
    return dep.get_run(run_id)["row_version"]


def depreciate(env, *months):
    out = []
    for m in months:
        run = env["dep"].save_draft(m)
        env["dep"].post(run, run_ver(env["dep"], run))
        out.append(run)
    return out


def ver(svc, doc_id):
    return svc.get_doc(doc_id)["row_version"]


def doc(env, *lines, kind="cash", day=M(2026, 12, 15), **kw):
    data = {"kind": kind, "disposal_date": day, "source_kind": "treasury", "treasury_id": env["trs"],
            "customer_id": env["cust"], "reason": "تالف — مايتصلحش", "has_vat": False, "catch_up": True,
            "lines": [{"asset_id": a, "price": p} for a, p in lines]}
    data.update(kw)
    return data


def entry_of(db, doc_id):
    return [(r["code"], r["debit"], r["credit"]) for r in db.fetch_all(
        "SELECT a.code, l.debit, l.credit FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id = l.entry_id "
        "JOIN acc.accounts a ON a.id = l.account_id WHERE e.source_type = 'asset_disposal' AND e.source_id = %s "
        "ORDER BY l.line_no", [doc_id])]


def depr_lines(db, asset_id):
    return [(r["period"], r["row_no"], r["amount"], r["src"]) for r in db.fetch_all(
        "SELECT period, row_no, amount, CASE WHEN disposal_id IS NULL THEN 'run' ELSE 'dsp' END AS src "
        "FROM acc.depreciation_lines WHERE asset_id = %s AND kind = 'depr' ORDER BY period", [asset_id])]


def clerk(db, *actions):
    admin_id = db.fetch_value("SELECT id FROM sec.app_users WHERE username = %s", [DEFAULT_ADMIN_USERNAME])
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {f"{PERM}.{a}" for a in actions})


# ---- القاعدة -------------------------------------------------------------------------------------------
def test_accounts_rules_and_indexes(env):
    db = env["db"]
    acc = {r["code"]: r for r in db.fetch_all(
        "SELECT a.code, a.is_leaf, a.account_type, a.classification, p.code AS parent FROM acc.accounts a "
        "JOIN acc.accounts p ON p.id = a.parent_id WHERE a.code IN ('4303', '55', '5501')")}
    assert acc["4303"]["parent"] == "43" and acc["4303"]["account_type"] == "revenue" and acc["4303"]["is_leaf"]
    assert acc["55"]["parent"] == "5" and not acc["55"]["is_leaf"] and acc["55"]["classification"] == "other_exp"
    assert acc["5501"]["parent"] == "55" and acc["5501"]["is_leaf"]
    keys = {r["key"]: r["code"] for r in db.fetch_all(
        "SELECT d.key, a.code FROM acc.default_accounts d JOIN acc.accounts a ON a.id = d.account_id "
        "WHERE d.key IN ('asset_gain', 'asset_loss')")}
    assert keys == {"asset_gain": "4303", "asset_loss": "5501"}
    assert db.fetch_value("SELECT prefix FROM core.document_types WHERE code = 'asset_disposal'") == "DSP"
    assert db.fetch_value("SELECT count(*) FROM acc.posting_rules WHERE doc_type = 'asset_disposal'") == 10
    idx = {r["indexdef"] for r in db.fetch_all(
        "SELECT indexdef FROM pg_indexes WHERE tablename IN ('asset_disposals', 'asset_disposal_lines', "
        "'depreciation_lines')")}
    for col in ("fiscal_year_id", "treasury_id", "bank_account_id", "customer_id", "tax_code_id", "created_by",
                "posted_by", "disposal_id", "asset_id", "category_id", "asset_account_id", "accum_account_id",
                "expense_account_id", "disposal_date"):
        assert any(f"({col}" in d for d in idx), col
    assert "acc.asset_disposals" in db.fetch_value(
        "SELECT prosrc FROM pg_proc WHERE proname = 'fiscal_years_voucher_guard'")


def test_db_guards(env):
    db = env["db"]
    a = add_asset(env, "لابتوب")
    draft_asset = add_asset(env, "شاشة", post=False)
    insert = ("INSERT INTO acc.asset_disposals (doc_no, disposal_date, fiscal_year_id, kind, reason) "
              "VALUES ('x', %s, (SELECT id FROM core.fiscal_years LIMIT 1), 'scrap', 'تالف') RETURNING id, doc_no")
    d1 = db.fetch_one(insert, [M(2026, 12, 1)])
    assert d1["doc_no"] == "DSP-2026-00001"
    cat = db.fetch_one("SELECT c.* FROM acc.asset_categories c WHERE seq = 1")

    def line(ex, doc_id, aid, **kw):
        row = dict(disposal_id=doc_id, line_no=1, asset_id=aid, category_id=cat["id"],
                   asset_account_id=cat["asset_account_id"], accum_account_id=cat["accum_account_id"],
                   expense_account_id=cat["expense_account_id"], cost=D_("38000"), accum_before=D_("0"),
                   accum_total=D_("0"), book_value=D_("38000"), price=D_("0"), vat_amount=D_("0"),
                   gain_loss=D_("-38000"))
        row.update(kw)
        ex.execute(f"INSERT INTO acc.asset_disposal_lines ({', '.join(row)}) VALUES "
                   f"({', '.join(['%s'] * len(row))})", list(row.values()))

    def totals(ex, doc_id, **kw):
        row = dict(asset_count=1, total_cost=D_("38000"), total_book=D_("38000"), loss_amount=D_("38000"))
        row.update(kw)
        ex.execute(f"UPDATE acc.asset_disposals SET {', '.join(f'{k} = %s' for k in row)} WHERE id = %s",
                   [*row.values(), doc_id])

    with pytest.raises(psycopg.errors.RaiseException, match="مسودة — بيتباع"):
        with db.atomic() as tx:
            line(tx, d1["id"], draft_asset)
    with pytest.raises(psycopg.errors.RaiseException, match="من غير سعر"):
        with db.atomic() as tx:
            line(tx, d1["id"], a, price=D_("100"), gain_loss=D_("-37900"))
    with pytest.raises(psycopg.errors.RaiseException, match="الإجماليات مش زي السطور"):
        with db.atomic() as tx:
            line(tx, d1["id"], a)
    with db.atomic() as tx:
        line(tx, d1["id"], a)
        totals(tx, d1["id"])
    # الأصل في مستندين ممنوع
    d2 = db.fetch_one(insert, [M(2026, 12, 2)])
    with pytest.raises(psycopg.errors.RaiseException, match="مايتحطش في مستندين"):
        with db.atomic() as tx:
            line(tx, d2["id"], a)
    # إلغاء ترحيل الأصل وهو في مستند ممنوع
    with pytest.raises(psycopg.errors.RaiseException, match="ترحيله مايتلغيش"):
        db.execute("UPDATE acc.fixed_assets SET status = 'draft' WHERE id = %s", [a])
    # الترحيل من غير قيد ممنوع (الفحص المؤجّل)
    with pytest.raises(psycopg.errors.RaiseException, match="من غير قيد"):
        db.execute("UPDATE acc.asset_disposals SET status = 'posted' WHERE id = %s", [d1["id"]])
    # إهلاك لحد البيع بيتسجّل مع ترحيل المستند بس
    with pytest.raises(psycopg.errors.RaiseException, match="مع ترحيل المستند"):
        db.execute("INSERT INTO acc.depreciation_lines (disposal_id, asset_id, category_id, period, kind, row_no, "
                   "amount, expense_account_id, accum_account_id) VALUES (%s, %s, %s, '2026-03-01', 'depr', 0, 1000, "
                   "%s, %s)", [d1["id"], a, cat["id"], cat["expense_account_id"], cat["accum_account_id"]])
    # المسح بيرجّع الرقم · الاستبعاد من غير سبب ممنوع (CHECK)
    db.execute("DELETE FROM acc.asset_disposals WHERE id = %s", [d1["id"]])
    assert db.fetch_value("SELECT count(*) FROM acc.asset_disposal_lines") == 0
    assert db.fetch_one(insert, [M(2026, 12, 3)])["doc_no"] == "DSP-2026-00001"
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO acc.asset_disposals (doc_no, disposal_date, fiscal_year_id, kind) "
                   "VALUES ('x', '2026-12-01', (SELECT id FROM core.fiscal_years LIMIT 1), 'scrap')")
    # التاريخ في سنة مقفولة / من غير سنة
    with pytest.raises(psycopg.errors.RaiseException, match="مفيش سنة مالية"):
        db.fetch_one(insert, [M(2027, 1, 5)])
    # مستندات البيع مع باقي المستندات في تغيير مدة السنة (وقفلها وفيها مسودة)
    with pytest.raises(psycopg.errors.RaiseException, match="بيع أصول"):
        db.execute("UPDATE core.fiscal_years SET end_date = '2026-11-30' WHERE year_code = '2026'")


# ---- الـ Service ---------------------------------------------------------------------------------------
def test_sale_with_catch_up_and_depreciation_draft(env):
    """بيع نقدي بضريبة: نوفمبر لسه مسودة إهلاك ← نوفمبر + ديسمبر مع البيع · مسودة الإهلاك «الأرقام اتغيّرت» ·
    القيد الواحد · الأصل بيخرج من الإهلاك · إلغاء الترحيل · بيع بعد ما الإهلاك اترحّل من جهاز تاني."""
    db, svc, dep, fa = env["db"], env["svc"], env["dep"], env["fa"]
    a = add_asset(env, "لابتوب")
    other = add_asset(env, "طابعة")
    depreciate(env, *[M(2026, m, 1) for m in range(3, 11)])               # مارس … أكتوبر = 8000
    nov = dep.save_draft(M(2026, 11, 1))                                  # مسودة نوفمبر فيها الأصلين
    data = doc(env, (a, "25000"), has_vat=True)
    st = svc.state(data)
    line = st["calc"]["lines"][0]
    assert (line["accum_before"], line["depr_amount"], line["depr_months"]) == (D_("8000"), D_("2000"), 2)
    assert (line["depr_from"], line["depr_to"]) == (M(2026, 11, 1), M(2026, 12, 1))
    assert (line["book_value"], line["vat_amount"], line["gain_loss"]) == (D_("28000"), D_("3500.00"), D_("-3000"))
    assert "⚠ 1 شهر" in line["note"] and st["ready"]
    kinds = [c[0] for c in st["checks"]]
    assert kinds[0] == "ok" and "warn" in kinds and any("DEP-2026-00009" in c[1] for c in st["checks"])
    assert st["exit_period"] == M(2027, 1, 1)
    doc_id = svc.save_draft(None, data)
    d = svc.get_doc(doc_id)
    assert d["doc_no"] == "DSP-2026-00001" and d["status"] == "draft" and d["total_amount"] == D_("28500.00")
    assert d["loss_amount"] == D_("3000.00") and svc.stale_message(d) == ""
    assert depr_lines(db, a)[-1][3] == "run"                               # لسه في مسودة الإهلاك
    assert svc.post(doc_id, ver(svc, doc_id)) == "DSP-2026-00001"
    assert entry_of(db, doc_id) == [
        ("5211", D_("2000.00"), D_("0")), ("120902", D_("0"), D_("2000.00")),
        ("110101", D_("28500.00"), D_("0")), ("120902", D_("10000.00"), D_("0")), ("5501", D_("3000.00"), D_("0")),
        ("1201", D_("0"), D_("38000.00")), ("2103", D_("0"), D_("3500.00"))]
    assert depr_lines(db, a)[-2:] == [(M(2026, 11, 1), 8, D_("1000.00"), "dsp"), (M(2026, 12, 1), 9, D_("1000.00"), "dsp")]
    # مسودة نوفمبر: الأصل اتشال منها واتعلّمت «الأرقام اتغيّرت» ← إعادة حساب ← تترحّل من غيره
    run = dep.get_run(nov)
    assert run["asset_count"] == 1 and "DSP-2026-00001" in run["stale_note"]
    assert "الأرقام اتغيّرت" in dep.month_state(M(2026, 11, 1))["message"]
    with pytest.raises(BusinessError, match="الأرقام اتغيّرت"):
        dep.post(nov, run_ver(dep, nov))
    dep.recalculate(nov, run_ver(dep, nov))
    assert dep.get_run(nov)["stale_note"] is None
    dep.post(nov, run_ver(dep, nov))
    dec = dep.save_draft(M(2026, 12, 1))
    assert {r["asset_id"] for r in dep.month_state(M(2026, 12, 1))["rows"]} == {other}   # المباع بره
    # كارت السجل: المجمع = 10000 · إلغاء ترحيل الأصل ممنوع
    info = fa.side_info(FixedAssetService.record_data(fa.get_asset(a)), posted=True, asset_id=a)
    assert info["accumulated"] == D_("10000.00")
    with pytest.raises(BusinessError, match="في مستند بيع DSP-2026-00001"):
        fa.unpost(a, fa.get_asset(a)["row_version"])
    # إلغاء ترحيل إهلاك نوفمبر ممنوع؟ لأ (الأصل مش فيه) — بس إلغاء ترحيل شهر فيه الأصل قبل البيع ممنوع
    dep.delete_draft(dec, run_ver(dep, dec))
    dep.unpost(nov, run_ver(dep, nov))
    dep.delete_draft(nov, run_ver(dep, nov))
    oct_run = dep.last_run()
    with pytest.raises(BusinessError, match="الغي ترحيل البيع الأول"):
        dep.unpost(oct_run["id"], oct_run["row_version"])
    # إلغاء ترحيل البيع: القيد والسطور بيتمسحوا · الأصل راجع في الخدمة
    svc.unpost(doc_id, ver(svc, doc_id))
    assert svc.get_doc(doc_id)["status"] == "draft" and entry_of(db, doc_id) == []
    assert [x[3] for x in depr_lines(db, a)] == ["run"] * 8
    # جهاز تاني رحّل إهلاك نوفمبر وديسمبر (فيهم الأصل) ← البيع «الأرقام اتغيّرت» ← إعادة حساب ← من غير إهلاك
    depreciate(env, M(2026, 11, 1), M(2026, 12, 1))
    assert "الأرقام اتغيّرت" in svc.stale_message(svc.get_doc(doc_id))
    with pytest.raises(BusinessError, match="الأرقام اتغيّرت"):
        svc.post(doc_id, ver(svc, doc_id))
    svc.recalculate(doc_id, ver(svc, doc_id))
    d = svc.get_doc(doc_id)
    assert (d["total_depr"], d["total_accum"]) == (D_("0.00"), D_("10000.00")) and svc.stale_message(d) == ""
    svc.post(doc_id, ver(svc, doc_id))
    assert entry_of(db, doc_id)[0] == ("110101", D_("28500.00"), D_("0"))
    # إلغاء ترحيل ديسمبر (فيه الأصل والبيع بعده) ممنوع من القاعدة
    with pytest.raises(BusinessError, match="الغي ترحيل البيع الأول"):
        dep.unpost(dep.last_run()["id"], dep.last_run()["row_version"])
    # بيع بتاريخ قبل آخر إهلاك مرحّل للأصل ممنوع
    st = svc.state(doc(env, (other, "5000"), day=M(2026, 10, 20)))
    assert not st["ready"] and any("الغي ترحيل إهلاك ديسمبر 2026 الأول" in c[1] for c in st["checks"])
    bad = svc.save_draft(None, doc(env, (other, "5000"), day=M(2026, 10, 20)))
    with pytest.raises(BusinessError, match="الغي ترحيل إهلاك ديسمبر 2026"):
        svc.post(bad, ver(svc, bad))
    assert db.fetch_value("SELECT count(*) FROM sec.audit_log WHERE entity = 'acc.asset_disposals'") == 6


def test_scrap_credit_gain_permissions(env):
    db, svc, dep = env["db"], env["svc"], env["dep"]
    a = add_asset(env, "لابتوب")
    b = add_asset(env, "سيرفر")
    depreciate(env, *[M(2026, m, 1) for m in range(3, 13)])               # مارس … ديسمبر = 10000
    c = add_asset(env, "كاميرا", purchase_date=M(2026, 11, 2), depreciation_start=M(2026, 11, 2), cost="1200",
                  salvage_value="0", life_years="1")                       # نوفمبر وديسمبر لسه مااتهلكوش
    # استبعاد من غير الشهور المتأخرة (التشيك بوكس متشال): المجمع = صفر والخسارة = التكلفة
    data = doc(env, (c, ""), kind="scrap", catch_up=False, day=M(2026, 12, 20))
    st = svc.state(data)
    ln = st["calc"]["lines"][0]
    assert ln["depr_amount"] == 0 and "التشيك بوكس متشال" in ln["note"] and ln["gain_loss"] == D_("-1200")
    scrap = svc.save_draft(None, data)
    svc.post(scrap, ver(svc, scrap))
    assert entry_of(db, scrap) == [("5501", D_("1200.00"), D_("0")), ("1201", D_("0"), D_("1200.00"))]
    # نفس الاستبعاد بالشهور المتأخرة: نوفمبر + ديسمبر = 200
    svc.unpost(scrap, ver(svc, scrap))
    d = svc.get_doc(scrap)
    svc.save_draft(scrap, {**svc.record_data(d), "catch_up": True}, d["row_version"])
    svc.post(scrap, ver(svc, scrap))
    assert entry_of(db, scrap) == [("5211", D_("200.00"), D_("0")), ("120902", D_("0"), D_("200.00")),
                                   ("120902", D_("200.00"), D_("0")), ("5501", D_("1000.00"), D_("0")),
                                   ("1201", D_("0"), D_("1200.00"))]
    # بيع آجل بمكسب لأصلين: حد الائتمان 1000 ← الموظف من غير «تجاوز حد الائتمان» بيترفض
    credit = svc.save_draft(None, doc(env, (a, "30000"), (b, "29000"), kind="credit", day=M(2026, 12, 31)))
    d = svc.get_doc(credit)
    assert d["asset_count"] == 2 and d["gain_amount"] == D_("3000.00") and d["loss_amount"] == D_("0.00")
    clerk(db, "view", "post")
    assert any(c[0] == "no" and "تجاوز حد الائتمان" in c[1] for c in svc.state(svc.record_data(d), credit)["checks"])
    with pytest.raises(BusinessError, match="تجاوز حد الائتمان"):
        svc.post(credit, d["row_version"])
    with pytest.raises(PermissionDenied):
        svc.unpost(scrap, ver(svc, scrap))
    clerk(db, "view", "post", "over_credit")
    svc.post(credit, d["row_version"])
    assert entry_of(db, credit) == [("1103", D_("59000.00"), D_("0")), ("120902", D_("20000.00"), D_("0")),
                                    ("1201", D_("0"), D_("76000.00")), ("4303", D_("0"), D_("3000.00"))]
    assert svc.customer_info(env["cust"])["balance"] == D_("59000.00")
    # عميل نقدي مايتباعش عليه آجل · الأصل اللي اتباع مش في المتاحين
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    with pytest.raises(BusinessError, match="عميل نقدي"):
        svc.save_draft(None, doc(env, (a, "1"), kind="credit", customer_id=env["cash_cust"]))
    assert svc.available_assets() == []
    # المسودة بتتمسح ورقمها بيرجع
    e = add_asset(env, "مكتب", purchase_date=M(2026, 12, 1), depreciation_start=M(2026, 12, 1))
    d1 = svc.save_draft(None, doc(env, (e, "100")))
    no = svc.get_doc(d1)["doc_no"]
    svc.delete_draft(d1, ver(svc, d1))
    d2 = svc.save_draft(None, doc(env, (e, "100")))
    assert svc.get_doc(d2)["doc_no"] == no
    # row_version
    old = ver(svc, d2)
    svc.recalculate(d2, old)
    with pytest.raises(ConcurrentEditError):
        svc.post(d2, old)
    assert dep.last_run()["status"] == "posted"


def test_registry():
    from app.services import permission_registry as reg

    t = reg.find_target("acc", "asset_disposals")
    assert t.name_ar == "بيع / استبعاد الأصول" and t.actions == (
        "view", "create", "edit", "save", "delete", "post", "unpost", "export", "over_credit")


# ---- جهازين ----------------------------------------------------------------------------------------------
def _together(*calls):
    done: dict[int, object] = {}

    def run(i, fn):
        try:
            done[i] = fn()
        except Exception as exc:  # noqa: BLE001
            done[i] = exc

    threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return [done[i] for i in range(len(calls))]


def test_two_devices(env):
    db = env["db"]
    a = add_asset(env, "لابتوب")
    depreciate(env, *[M(2026, m, 1) for m in range(3, 11)])
    s1, s2 = env["svc"], AssetDisposalService(Database(db.settings))
    d2 = DepreciationService(s2.db)
    try:
        # الاتنين بيحطوا نفس الأصل في مسودة في نفس اللحظة ← واحد بس
        res = _together(lambda: s1.save_draft(None, doc(env, (a, "20000"))),
                        lambda: s2.save_draft(None, doc(env, (a, "21000"))))
        ok = [r for r in res if isinstance(r, int)]
        assert len(ok) == 1 and isinstance(next(r for r in res if not isinstance(r, int)), BusinessError), res
        doc_id = ok[0]
        assert db.fetch_value("SELECT count(*) FROM acc.asset_disposal_lines") == 1
        # الاتنين دوسوا «ترحيل» لنفس المستند ← واحد بس
        v = ver(s1, doc_id)
        res = _together(lambda: s1.post(doc_id, v), lambda: s2.post(doc_id, v))
        assert sorted(type(r).__name__ for r in res) == ["ConcurrentEditError", "str"], res
        assert db.fetch_value("SELECT count(*) FROM acc.journal_entries WHERE source_type = 'asset_disposal'") == 1
        s1.unpost(doc_id, ver(s1, doc_id))
        # البيع (ديسمبر — نوفمبر وديسمبر معاه) وترحيل إهلاك نوفمبر في نفس اللحظة ← واحد بس بيعدّي والتاني
        # «الأرقام اتغيّرت» — ونوفمبر مايتحسبش مرتين أبداً
        nov = d2.save_draft(M(2026, 11, 1))
        res = _together(lambda: s1.post(doc_id, ver(s1, doc_id)), lambda: d2.post(nov, run_ver(d2, nov)))
        assert sum(isinstance(r, str) for r in res) == 1, res
        bad = next(r for r in res if not isinstance(r, str))
        assert isinstance(bad, BusinessError) and "الأرقام اتغيّرت" in str(bad), res
        assert db.fetch_value("SELECT count(*) FROM acc.depreciation_lines WHERE asset_id = %s "
                              "AND period = '2026-11-01'", [a]) == 1
        total = db.fetch_value("SELECT sum(amount) FROM acc.depreciation_lines WHERE asset_id = %s", [a])
        assert total == D_("10000.00") if isinstance(res[0], str) else total == D_("9000.00")
    finally:
        s2.db.close()


# ---- الشاشة ------------------------------------------------------------------------------------------
import os  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture()
def ui(env, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from app.ui.common import messages

    app = QApplication.instance() or QApplication([])
    shown: list[str] = []
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, text: shown.append(text) or True)
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    env.update(app=app, shown=shown)
    return env


def make_screen(db):
    from app.ui.screens.asset_disposals_screen import AssetDisposalsScreen

    return AssetDisposalsScreen(AssetDisposalService(db))


def _q(day):
    from PySide6.QtCore import QDate

    return QDate(day.year, day.month, day.day)


def test_screen_flow(ui):
    from app.ui.screens.asset_disposals_screen import L_DEPR, L_GL, L_NOTE, L_PRICE

    db, shown = ui["db"], ui["shown"]
    a = add_asset(ui, "لابتوب")
    b = add_asset(ui, "طابعة")
    depreciate(ui, *[M(2026, m, 1) for m in range(3, 11)])
    screen = make_screen(db)
    assert screen.doc is None and screen.no_edit.text().startswith("(بيتصرف")
    assert screen.source_edit.currentData() == ui["trs"] and screen.vat_check.isChecked()
    assert not screen.draft_button.isEnabled() and not screen.post_button.isEnabled()
    screen.date_edit.setDate(_q(M(2026, 12, 15)))
    screen.asset_edit.set_value(a)
    screen.price_edit.setText("25000")
    screen.add_line()
    t = screen.line_table
    assert t.rowCount() == 1 and t.item(0, L_DEPR).text() == "2,000.00" and t.item(0, L_GL).text() == "(3,000.00)"
    assert "⚠ 1 شهر" in t.item(0, L_NOTE).text()
    assert screen.side["book"].text() == "28,000.00" and screen.net_value.text() == "28,500.00"
    assert screen.loss_value.text() == "3,000.00" and not screen.gl_box_loss.isHidden()
    assert screen.depr_table.item(0, 3).text().startswith("⏳") and screen.depr_table.item(1, 3).text().startswith("🏷")
    assert screen.entry_table.rowCount() == 10 and screen.entry_table.item(0, 0).text() == "— الإهلاك لحد البيع —"
    # السعر بيتعدّل من الجدول
    t.item(0, L_PRICE).setText("30000")
    assert screen.lines[0]["price"] == "30000" and screen.line_table.item(0, L_GL).text() == "2,000.00"
    assert screen.gain_value.text() == "2,000.00" and screen.gl_box_loss.isHidden()
    # الآجل من غير عميل: الأرقام فاضلة ظاهرة و«اختار العميل»
    screen.kind_chips["credit"].setChecked(True)
    assert screen.line_table.rowCount() == 1 and "اختار العميل" in screen.checks_label.text()
    screen.customer_edit.set_value(ui["cust"])
    assert "حد الائتمان 1,000.00" in screen.customer_info.text() and "هيعدّي بصلاحية" in screen.checks_label.text()
    screen.kind_chips["cash"].setChecked(True)
    screen.save_draft()
    assert "DSP-2026-00001" in shown[-1] and screen.doc["status"] == "draft" and not screen.dirty
    assert screen.post_button.isEnabled() and screen.delete_draft_button.isEnabled()
    # إهلاك نوفمبر اترحّل من جهاز تاني ← «الأرقام اتغيّرت» ← إعادة حساب
    depreciate(ui, M(2026, 11, 1))
    screen.load(screen.doc["id"])
    assert "الأرقام اتغيّرت" in screen.message_label.text() and not screen.post_button.isEnabled()
    screen.recalculate()
    assert screen.message_label.isHidden() and screen.line_table.item(0, L_DEPR).text() == "1,000.00"
    screen.post_doc()
    assert "اترحّل DSP-2026-00001" in shown[-1] and screen.doc["status"] == "posted"
    assert screen.unpost_button.isEnabled() and not screen.date_edit.isEnabled() and screen.add_frame.isHidden()
    assert screen.depr_table.item(0, 2).text() == "ديسمبر 2026" and screen.entry_table.rowCount() > 4
    # البحث بيلاقيه · مستند جديد · المسودة بتتمسح
    from app.ui.screens.asset_disposals_screen import AssetDisposalSearchDialog

    dialog = AssetDisposalSearchDialog(screen.service, screen.format_cell)
    assert dialog.table.rowCount() == 1 and "1 مستند" in dialog.count.text()
    dialog.deleteLater()
    screen.ask_new()
    assert screen.doc is None and screen.lines == []
    screen.kind_chips["scrap"].setChecked(True)
    screen.date_edit.setDate(_q(M(2026, 12, 20)))
    screen.asset_edit.set_value(b)
    screen.add_line()
    assert screen.side_frames["price"].isHidden() and screen.loss_caption.text() == "خسارة الاستبعاد"
    screen.save_draft()
    screen.delete_doc()
    assert screen.doc is None and db.fetch_value("SELECT count(*) FROM acc.asset_disposals") == 1
    screen.dirty = False
    screen.deleteLater()


def test_screen_registry():
    from app.ui.screen_registry import SCREEN_FACTORIES

    assert "asset_disposals" in SCREEN_FACTORIES


def test_register_tab_and_banner(ui):
    """«سجل الأصول الثابتة»: شريط «مباع» + تبويب «🏷️ البيع / الاستبعاد» + جدول الإهلاك بيبيّن «لحد البيع» و«بعد البيع»."""
    from app.ui.screens.fixed_assets_screen import FixedAssetsScreen

    db, svc = ui["db"], ui["svc"]
    a = add_asset(ui, "لابتوب")
    b = add_asset(ui, "طابعة")
    depreciate(ui, *[M(2026, m, 1) for m in range(3, 11)])
    doc_id = svc.save_draft(None, doc(ui, (a, "25000")))
    screen = FixedAssetsScreen(FixedAssetService(db))
    screen.load(a)
    screen._refresh_side()
    assert "مسودة بيع DSP-2026-00001" in screen.sold_label.text() and screen.tabs.tabText(screen.disposal_index).endswith("📝")
    svc.post(doc_id, ver(svc, doc_id))
    screen.load(a)
    screen._refresh_side()
    assert not screen.sold_label.isHidden() and "مباع — DSP-2026-00001 بتاريخ 15/12/2026" in screen.sold_label.text()
    assert screen.tabs.tabText(screen.disposal_index).endswith("✔")
    assert screen.status_label.text() == "🏷️ مباع — DSP-2026-00001"
    values = {screen.disposal_table.item(r, 0).text(): screen.disposal_table.item(r, 1).text()
              for r in range(screen.disposal_table.rowCount())}
    assert values["إهلاك لحد البيع"] == "2,000.00 (2 شهر: 11/2026 ← 12/2026)" and values["خسارة"] == "3,000.00"
    assert values["القيمة الدفترية"] == "28,000.00" and values["المستند"].startswith("DSP-2026-00001 — مرحّل")
    states = [screen.sched_table.item(r, 5).text() for r in range(screen.sched_table.rowCount())]
    assert states[:8] == [f"✔ DEP-2026-0000{i}" for i in range(1, 9)]
    assert states[8:10] == ["🏷️ لحد البيع DSP-2026-00001"] * 2 and set(states[10:]) == {"✖ بعد البيع — خرج من الخدمة"}
    assert screen.kpi_values["accum"].text().replace("⁦", "").replace("⁩", "") == "10,000.00"
    # الأصل التاني في الخدمة
    screen.load(b)
    screen._refresh_side()
    assert screen.sold_label.isHidden() and "في الخدمة" in screen.disposal_label.text()
    screen.deleteLater()
