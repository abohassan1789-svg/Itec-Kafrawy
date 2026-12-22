"""اختبارات «📒 دفتر الأستاذ» (المرحلة 12 — النموذج 1 «حساب ورا حساب» + ردود المستخدم 2026-12-10):
بيفتح على كل الدليل وآخر شهرين · الرصيد السابق والجاري · **رصيد كل حساب = «كشف الحساب ودفتر الأستاذ»** (فرعي ورئيسي
وكل مستويات التجميع) · إجمالي الدفتر متوازن · مستوى التجميع (والحساب المختار مابيتجمّعش فوق نفسه) · كذا حساب ·
الحسابات اللي مالهاش حركة · المسودات · فلاتر مركز التكلفة / أمر التوريد / الطرف (والرصيد السابق بنفس الفلتر) · البحث ·
إجمالي كل شهر · الصفحات · الصلاحيات · جهاز تاني بيرحّل · تفضيلات المستخدم (الأعمدة) · الشاشة والقايمة.

البيانات (كلها وهمية — مركزين تكلفة «أ» و«ب» وأمر توريد PRJ-G وعميل «شركة النور»):
* 2025-12-20 رصيد قديم: الخزينة 110101 مدين 1,000 / المبيعات 4101.
* 2026-10-15 إيجار 300 (مركز «أ») من الخزينة.
* 2026-11-03 فاتورة يدوي: العملاء 1103 مدين 1,140 (العميل) / المبيعات 1,140 (أمر التوريد · مركز «ب»).
* 2026-11-06 تحصيل 500 في الخزينة من العميل · 2026-11-30 إيجار 200 (مركز «أ») من خزينة النثريات 110102.
* 2026-12-01 تحويل 400 من الخزينة للبنك 110201 · 2026-12-09 مسودة كهرباء 70 (مركز «أ») من النثريات.
* 2027-01-05 بيع 50 في الخزينة (بعد الفترة).
"""

from __future__ import annotations

import datetime as dt
import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decimal import Decimal

import pytest
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.database.db import Database
from app.repositories import general_ledger_repository as ledger_sql
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError, PermissionDenied
from app.services.general_ledger_service import GeneralLedgerService, last_two_months
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.statement_service import StatementService
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages

D_ = Decimal
D = dt.date
F, T = D(2026, 11, 1), D(2026, 12, 31)
LEAVES = ("110101", "110102", "110201", "1103", "4101", "5202", "5203")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def env(qapp, temp_db, monkeypatch):
    migrator.migrate(temp_db)
    db = temp_db
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2025', '2025-01-01', '2025-12-31'), ('2026', '2026-01-01', '2026-12-31'), "
               "('2027', '2027-01-01', '2027-12-31')")
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    shown: list[str] = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    acc = {code: one(db, "SELECT id FROM acc.accounts WHERE code = %s", code) for code in
           LEAVES + ("1", "11", "1101", "1102", "4", "5", "52", "110202")}
    leafs = {r["code"] for r in db.fetch_all("SELECT code FROM acc.accounts WHERE code = ANY(%s) AND is_leaf",
                                             [list(LEAVES)])}
    assert leafs == set(LEAVES)
    group = one(db, "SELECT id FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
    cus = one(db, "INSERT INTO party.customers (code, name_ar, group_id, currency_code) "
                  "VALUES ('1', 'شركة النور للمقاولات', %s, 'EGP') RETURNING id", group)
    root_cc = one(db, "INSERT INTO acc.cost_centers (code, name_ar, is_leaf) VALUES ('9', 'مراكز الاختبار', false) "
                      "RETURNING id")
    cc_a = one(db, "INSERT INTO acc.cost_centers (code, name_ar, parent_id) VALUES ('91', 'مركز أ', %s) RETURNING id",
               root_cc)
    cc_b = one(db, "INSERT INTO acc.cost_centers (code, name_ar, parent_id) VALUES ('92', 'مركز ب', %s) RETURNING id",
               root_cc)
    prj = one(db, "INSERT INTO acc.projects (code, name, customer_id, cost_center_id, currency_code) "
                  "VALUES ('PRJ-G', 'توريد البرج', %s, %s, 'EGP') RETURNING id", cus, cc_b)
    e = {
        "OLD": entry(db, "2025-12-20", "رصيد قديم", [("110101", 1000, 0), ("4101", 0, 1000)]),
        "RENT10": entry(db, "2026-10-15", "إيجار أكتوبر", [("5202", 300, 0, {"cc": cc_a}), ("110101", 0, 300)]),
        "INV": entry(db, "2026-11-03", "فاتورة بيع آجل", [("1103", 1140, 0, {"customer": cus}),
                                                           ("4101", 0, 1140, {"cc": cc_b, "prj": prj})]),
        "RV": entry(db, "2026-11-06", "تحصيل من العميل", [("110101", 500, 0), ("1103", 0, 500, {"customer": cus})]),
        "RENT11": entry(db, "2026-11-30", "إيجار نوفمبر", [("5202", 200, 0, {"cc": cc_a}), ("110102", 0, 200)]),
        "TRF": entry(db, "2026-12-01", "تحويل للبنك", [("110201", 400, 0), ("110101", 0, 400)]),
        "DRAFT": entry(db, "2026-12-09", "كهرباء ديسمبر", [("5203", 70, 0, {"cc": cc_a}), ("110102", 0, 70)],
                       post=False),
        "NEXT": entry(db, "2027-01-05", "بيع يناير", [("110101", 50, 0), ("4101", 0, 50)]),
    }
    yield {"db": db, "service": GeneralLedgerService(db), "acc": acc, "cus": cus, "cc_a": cc_a, "cc_b": cc_b,
           "root_cc": root_cc, "prj": prj, "e": e, "shown": shown}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def entry(db, d, desc, lines, post=True):
    """قيد يدوي بالـ SQL — السطر: (حساب، مدين، دائن، [{"cc", "prj", "customer"}])."""
    year = one(db, "SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date", d)
    eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, %s, %s) "
                  "RETURNING id", d, year, desc)
    for n, line in enumerate(lines, start=1):
        code, dr, cr, *rest = line
        dims = rest[0] if rest else {}
        db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, cost_center_id, "
                   "project_id, customer_id) VALUES (%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), %s, %s, "
                   "%s, %s, %s)", [eid, n, code, dr, cr, dims.get("cc"), dims.get("prj"), dims.get("customer")])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def groups(res):
    """{كود المجموعة: (رصيد سابق، آخر المدة)} من صفوف العرض."""
    out, code = {}, None
    for r in res["rows"]:
        if r["kind"] == "group":
            code = r["account_code"]
        elif r["kind"] == "prev":
            out[code] = [r["balance"], None]
        elif r["kind"] == "end":
            out[code][1] = r["balance"]
    return {k: tuple(v) for k, v in out.items()}


def lines_of(res):
    return [r for r in res["rows"] if r["kind"] == "line"]


def ledger(db, account_id, date_from=F, date_to=T, grouping="main"):
    """رصيد الحساب في «📑 كشف الحساب ودفتر الأستاذ» (الشاشة الموجودة)."""
    return StatementService(db).statement("account", account_id, date_from, date_to, grouping)


# ---- الدفتر -------------------------------------------------------------------------
def test_default_period_and_all_chart(env):
    """بيفتح على كل الدليل وآخر شهرين · كل حساب ليه حركة أو رصيد حساب ورا حساب · الإجمالي متوازن."""
    assert last_two_months(D(2026, 12, 10)) == (F, T)
    assert last_two_months(D(2027, 1, 15)) == (D(2026, 12, 1), D(2027, 1, 31))
    res = env["service"].statement(date_from=F, date_to=T)
    assert res["is_all"] and res["level"] is None and res["accounts"] == []
    g = groups(res)
    assert list(g) == ["110101", "110102", "110201", "1103", "4101", "5202"]      # بترتيب الكود · المسودة برّه
    assert g["110101"] == (D_(700), D_(800)) and g["110102"] == (0, D_(-200)) and g["110201"] == (0, D_(400))
    assert g["1103"] == (0, D_(640)) and g["4101"] == (D_(-1000), D_(-2140)) and g["5202"] == (D_(300), D_(500))
    assert res["groups"] == 6 and res["lines"] == 8 and res["debit"] == res["credit"] == D_(2240)
    assert res["balanced"] and res["prev"] == 0 and res["end"] == 0
    kinds = [r["kind"] for r in res["rows"]]
    assert kinds[:6] == ["group", "prev", "line", "line", "total", "end"]
    assert kinds[-2:] == ["grand_total", "grand_end"]
    cash = [r for r in lines_of(res) if r["account_code"] == "110101"]
    assert [r["balance"] for r in cash] == [D_(1200), D_(800)]
    assert cash[0]["party"] == "شركة النور للمقاولات" and cash[0]["party_kind_name"] == "عميل"   # طرف القيد
    sale = next(r for r in lines_of(res) if r["account_code"] == "4101")
    assert sale["project"] == "PRJ-G" and sale["cost_center"] == "92 مركز ب" and not sale["is_draft"]


@pytest.mark.parametrize("code", LEAVES + ("1", "11", "1101", "4", "5", "52"))
@pytest.mark.parametrize("period", [(F, T), (D(2026, 1, 1), D(2026, 12, 31)), (D(2026, 11, 4), D(2026, 12, 5))])
def test_balance_matches_account_statement(env, code, period):
    """رصيد أي حساب (فرعي أو رئيسي «كشف واحد») = رصيده في «كشف الحساب ودفتر الأستاذ» بالقرش."""
    db, acc, service = env["db"], env["acc"], env["service"]
    expected = ledger(db, acc[code], *period)
    level = int(one(db, "SELECT level FROM acc.accounts WHERE id = %s", acc[code]))
    res = service.statement([acc[code]], level=None if code in LEAVES else level, date_from=period[0],
                            date_to=period[1], show_empty=True)
    assert res["groups"] == 1
    assert (res["prev"], res["debit"], res["credit"], res["end"]) == (
        expected["prev"], expected["debit"], expected["credit"], expected["end"])
    assert groups(res)[code] == (expected["prev"], expected["end"])


def test_levels_and_subaccounts(env):
    db, acc, service = env["db"], env["acc"], env["service"]
    # كل الدليل بالمستوى 1 ← الجذور · رصيد كل جذر = كشف الحساب
    res = service.statement(level=1, date_from=F, date_to=T)
    g = groups(res)
    assert list(g) == ["1", "4", "5"]
    for code in g:
        assert g[code][1] == ledger(db, acc[code])["end"]
    assert res["balanced"] and "(بكل اللي تحته)" in res["rows"][0]["label"]
    # حساب رئيسي «كل فرعي لوحده» = الفرعيات بتاعته (زي «بالفرعية» في الشاشة الموجودة)
    res = service.statement([acc["11"]], date_from=F, date_to=T)
    assert list(groups(res)) == ["110101", "110102", "110201", "1103"]
    assert res["end"] == ledger(db, acc["11"])["end"] == D_(1640)
    # المستوى 3 جوه «11» ← النقدية 1101 كشف واحد والبنوك 1102 · العملاء (مستوى 3 فرعي) لوحده
    res = service.statement([acc["11"]], level=3, date_from=F, date_to=T)
    assert list(groups(res)) == ["1101", "1102", "1103"]
    assert groups(res)["1101"][1] == ledger(db, acc["1101"])["end"] == D_(600)
    # الحساب المختار أعمق من المستوى ← مابيتجمّعش فوق نفسه
    res = service.statement([acc["110101"]], level=1, date_from=F, date_to=T)
    assert list(groups(res)) == ["110101"] and res["groups"] == 1
    # كذا حساب (والأب مع ابنه مابيتكرروش)
    res = service.statement([acc["110201"], acc["110101"], acc["1101"]], date_from=F, date_to=T)
    assert list(groups(res)) == ["110101", "110102", "110201"] and [a["code"] for a in res["accounts"]] == [
        "1101", "110101", "110201"]
    assert res["end"] == D_(1000) and [r["kind"] for r in res["rows"]][-2:] == ["grand_total", "grand_end"]
    with pytest.raises(BusinessError):
        service.statement(level=7, date_from=F, date_to=T)
    with pytest.raises(BusinessError):
        service.statement([999999], date_from=F, date_to=T)
    assert service.max_level() >= 3


def test_empty_drafts_and_filters(env):
    db, acc, service = env["db"], env["acc"], env["service"]
    assert [p["code"] for p in service.projects()] == ["PRJ-G"]
    assert {"91", "92"} <= {c["code"] for c in service.cost_centers()}
    assert "شركة النور للمقاولات" in [p["name"] for p in service.parties("customer")]
    # الحسابات اللي مالهاش حركة: مقفولة افتراضياً · بـ show_empty بتطلع برصيد صفر
    res = service.statement([acc["1102"]], date_from=F, date_to=T)
    assert list(groups(res)) == ["110201"]
    res = service.statement([acc["1102"]], date_from=F, date_to=T, show_empty=True)
    assert groups(res)["110202"] == (0, 0)
    # حساب ليه رصيد ومالوش حركة في الفترة ← بيظهر برصيده
    res = service.statement([acc["4101"]], date_from=D(2026, 12, 1), date_to=T)
    assert groups(res)["4101"] == (D_(-2140), D_(-2140)) and res["lines"] == 0
    # المسودات
    res = service.statement([acc["5"]], date_from=F, date_to=T)
    assert list(groups(res)) == ["5202"]
    res = service.statement([acc["5"]], date_from=F, date_to=T, include_drafts=True)
    draft = next(r for r in lines_of(res) if r["is_draft"])
    assert groups(res)["5203"] == (0, D_(70)) and draft["doc_type_name"].startswith("مسودة")
    # مركز التكلفة (والرصيد السابق بنفس الفلتر) — المركز الرئيسي = كل اللي تحته
    res = service.statement(date_from=F, date_to=T, cost_center_id=env["cc_a"])
    assert groups(res) == {"5202": (D_(300), D_(500))} and res["dim_filtered"]
    res = service.statement(date_from=F, date_to=T, cost_center_id=env["root_cc"])
    assert list(groups(res)) == ["4101", "5202"]
    # أمر التوريد · الطرف
    res = service.statement(date_from=F, date_to=T, project_id=env["prj"])
    assert groups(res) == {"4101": (0, D_(-1140))}
    res = service.statement(date_from=F, date_to=T, party_kind="customer", party_id=env["cus"])
    assert groups(res) == {"1103": (0, D_(640))}
    with pytest.raises(BusinessError):
        service.statement(date_from=F, date_to=T, party_kind="x", party_id=1)


def test_search_monthly_and_paging(env):
    acc, service = env["acc"], env["service"]
    # البحث فلتر عرض: الإجماليات والرصيد الجاري على كل الحركات
    res = service.statement([acc["110101"]], date_from=F, date_to=T, search="تحويل")
    assert [r["description"] for r in lines_of(res)] == ["تحويل للبنك"] and lines_of(res)[0]["balance"] == D_(800)
    assert res["filtered"] and res["shown"] == 1 and res["debit"] == D_(500) and res["credit"] == D_(400)
    total = next(r for r in res["rows"] if r["kind"] == "total")
    assert "من غير البحث" in total["label"]
    # إجمالي كل شهر
    res = service.statement([acc["11"]], date_from=F, date_to=T, monthly=True)
    months = [(r["label"], r["debit"], r["credit"]) for r in res["rows"] if r["kind"] == "month"]
    assert months[:2] == [("إجمالي نوفمبر 2026", D_(500), 0), ("إجمالي ديسمبر 2026", 0, D_(400))]
    assert not any(r["kind"] == "month" for r in service.statement([acc["11"]], date_from=F, date_to=T)["rows"])
    # الصفحات: المجموعة بتكمّل في الصفحة اللي بعدها برصيد منقول
    full = lines_of(service.statement(date_from=F, date_to=T, page_size=None))
    paged, page = [], 1
    while True:
        res = service.statement(date_from=F, date_to=T, page=page, page_size=5)
        paged += lines_of(res)
        if page == 1:
            assert res["pages"] == 2 and not any(r["kind"] == "grand_total" for r in res["rows"])
        if page == 2:                                     # العملاء 1103 بيكمّل من الصفحة الأولى
            assert "1103" in res["rows"][0]["label"] and "(تكملة)" in res["rows"][0]["label"]
            assert res["rows"][1]["kind"] == "carry" and res["rows"][1]["balance"] == D_(1140)
        if page >= res["pages"]:
            assert res["rows"][-1]["kind"] == "grand_end"
            break
        page += 1
    assert [(r["entry_id"], r["balance"]) for r in paged] == [(r["entry_id"], r["balance"]) for r in full]
    assert service.statement(date_from=F, date_to=T, page=99, page_size=5)["page"] == 1     # اتشالت ← الأولى


def many_entries(env, count=60):
    """حركات كتير على كل الحسابات (بيان على السطر · عميل على سطر واحد · مركز · أمر توريد · مسودات) بترتيب ثابت."""
    import random

    rng, db = random.Random(7), env["db"]
    for n in range(count):
        day = D(2026, 10, 1) + dt.timedelta(days=rng.randrange(92))
        debit, credit = rng.sample(LEAVES, 2)
        amount = rng.randrange(1, 900)
        dims = [{"cc": rng.choice([None, env["cc_a"], env["cc_b"]]), "prj": rng.choice([None, env["prj"]]),
                 "customer": env["cus"] if code == "1103" else None} for code in (debit, credit)]
        eid = entry(db, day, f"قيد {n % 7}", [(debit, amount, 0, dims[0]), (credit, 0, amount, dims[1])], post=False)
        if n % 3 == 0:
            db.execute("UPDATE acc.journal_lines SET description = %s WHERE entry_id = %s AND line_no = 1",
                       [f"بيان السطر {n % 5}", eid])
        if n % 6:
            db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])


@pytest.mark.parametrize("search", ["", "قيد 3", "السطر 2", "النور"])
@pytest.mark.parametrize("level", [None, 1, 3])
def test_pages_equal_the_whole_ledger(env, level, search):
    """أي حجم صفحة: الصفحات ورا بعض = الدفتر كله (السطور · الرصيد الجاري · إجمالي الشهور) والرصيد المنقول = رصيد اللي قبله."""
    many_entries(env)
    service = env["service"]
    kw = dict(date_from=F, date_to=T, level=level, include_drafts=True, show_empty=True, monthly=True, search=search)
    keep = ("line", "month", "prev", "total", "end")
    strip = lambda rows: [{k: v for k, v in r.items() if k != "id"} for r in rows if r["kind"] in keep]  # noqa: E731
    full = service.statement(page_size=None, **kw)
    assert lines_of(full) and full["shown"] == len(lines_of(full))
    if not search:                                          # الرصيد الجاري محسوب من الأول سطر سطر
        balance = None
        for row in full["rows"]:
            if row["kind"] == "prev":
                balance = row["balance"]
            elif row["kind"] == "line":
                balance += row["debit"] - row["credit"]
                assert row["balance"] == balance
            elif row["kind"] == "end":
                assert row["balance"] == balance
    for size in (1, 4, 13):
        pages = [service.statement(page=1, page_size=size, **kw)]
        pages += [service.statement(page=n, page_size=size, **kw) for n in range(2, pages[0]["pages"] + 1)]
        assert strip([r for p in pages for r in p["rows"]]) == strip(full["rows"])
        for before, after in zip(pages, pages[1:]):
            if after["rows"][1]["kind"] == "carry" and not search:
                assert after["rows"][1]["balance"] == lines_of(before)[-1]["balance"]


@pytest.mark.parametrize("drafts", [False, True])
@pytest.mark.parametrize("period", [(F, T), (D(2026, 11, 10), D(2026, 11, 20)), (D(2025, 1, 1), D(2027, 12, 31)),
                                    (D(2028, 1, 1), D(2028, 1, 31)), (D(2020, 1, 1), D(2020, 1, 31))])
def test_whole_chart_summary_is_the_same_both_ways(env, monkeypatch, period, drafts):
    """«كل الدليل»: الرصيد السابق بالطرح (الفترة القريبة) = الجمع العادي، بالمسودات القديمة وقيود بعد «إلى»."""
    many_entries(env)
    entry(env["db"], "2026-10-02", "مسودة قديمة", [("5203", 33, 0), ("110102", 0, 33)], post=False)
    service, repo = env["service"], env["service"].repository
    used = []
    real = repo._summary_by_difference
    monkeypatch.setattr(repo, "_summary_by_difference", lambda *a: used.append(1) or real(*a))
    for level, empty in ((None, False), (None, True), (1, False), (3, True)):
        kw = dict(date_from=period[0], date_to=period[1], level=level, show_empty=empty, include_drafts=drafts,
                  monthly=True, page_size=None)
        monkeypatch.setattr(ledger_sql, "LATE_ENTRIES", 100_000)
        fast = service.statement(**kw)
        assert len(used) == 1
        monkeypatch.setattr(ledger_sql, "LATE_ENTRIES", -1)
        assert service.statement(**kw) == fast and len(used) == 1
        used.clear()


def test_filtered_ledger_reads_its_own_lines_only(env, monkeypatch):
    """حساب مختار أو فلتر ← الجمع العادي على سطوره هو (الـ index)، مش كل سطور الدفتر."""
    monkeypatch.setattr(env["service"].repository, "_summary_by_difference", lambda *_a: pytest.fail("كل السطور"))
    for kw in (dict(account_ids=[env["acc"]["1103"]]), dict(cost_center_id=env["cc_a"]), dict(project_id=env["prj"]),
               dict(party_kind="customer", party_id=env["cus"])):
        assert lines_of(env["service"].statement(date_from=F, date_to=T, **kw))


def test_repeated_use_keeps_planning_for_the_period(env):
    """تكرار الدفتر في نفس الجلسة مايحوّلش القاعدة لخطة عامة محفوظة (كانت بتخلّي الشهر الواحد 75 ثانية بدل ثانية)."""
    for _ in range(12):
        env["service"].statement(date_from=F, date_to=T, monthly=True)
    plans = env["db"].fetch_all("SELECT generic_plans, custom_plans FROM pg_prepared_statements "
                                "WHERE statement LIKE '%%acc.journal_lines%%' AND statement LIKE '%%unnest(%%'")
    assert plans and all(p["generic_plans"] == 0 and p["custom_plans"] > 0 for p in plans)


def test_permissions(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)

    def as_user(perms):
        SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False}, set(perms))

    as_user({"acc.account_statement.view", "rep.treasury_statement.view"})
    for call in (lambda: env["service"].statement(date_from=F, date_to=T), lambda: env["service"].accounts(),
                 lambda: env["service"].cost_centers()):
        with pytest.raises(PermissionDenied):
            call()
    as_user({"rep.general_ledger.view"})
    assert env["service"].statement(date_from=F, date_to=T)["balanced"]
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.general_ledger%%'")}
    assert codes == {"rep.general_ledger.view", "rep.general_ledger.export"}


def test_other_device_posts_meanwhile(env, monkeypatch):
    """جهاز تاني بيرحّل وإحنا بنقرا: الدفتر متطابق مع نفسه (لقطة واحدة) ومابيقفلش على التاني."""
    db, acc = env["db"], env["acc"]
    other = Database(db.settings)
    try:
        service = GeneralLedgerService(db)
        real = service.repository.summary
        posted: list[int] = []

        def summary_then_post(*args, **kwargs):
            value = real(*args, **kwargs)
            if not posted:
                posted.append(entry(other, "2026-12-15", "من جهاز تاني", [("110101", 250, 0), ("4101", 0, 250)]))
            return value

        monkeypatch.setattr(service.repository, "summary", summary_then_post)
        res = service.statement([acc["110101"]], date_from=F, date_to=T)
        assert posted and res["end"] == D_(800) and len(lines_of(res)) == 2
        monkeypatch.setattr(service.repository, "summary", real)
        assert service.statement([acc["110101"]], date_from=F, date_to=T)["end"] == D_(1050)
    finally:
        other.close()


def test_user_prefs(env):
    """«⚙ الأعمدة» بتتحفظ للمستخدم نفسه (أي جهاز) — ومن غير حد داخل ← الافتراضي."""
    db = env["db"]
    prefs = UserPrefsService(db)
    assert prefs.get("general_ledger.columns", ["x"]) == ["x"]
    prefs.set("general_ledger.columns", ["entry_date", "debit"])
    prefs.set("general_ledger.columns", ["entry_date", "party"])
    assert UserPrefsService(Database(db.settings)).get("general_ledger.columns") == ["entry_date", "party"]
    assert one(db, "SELECT count(*) FROM sec.user_prefs") == 1
    SESSION.clear()
    assert prefs.get("general_ledger.columns", "default") == "default"
    prefs.set("general_ledger.columns", ["y"])                               # من غير حد داخل ← مفيش حفظ
    assert one(db, "SELECT count(*) FROM sec.user_prefs") == 1


# ---- الشاشة ---------------------------------------------------------------------------
def make_screen(env, opened=None):
    from app.ui.screens.general_ledger_screen import GeneralLedgerScreen

    opened = opened if opened is not None else []

    class FakeWindow:
        def load(self, entry_id):
            opened.append(("load", entry_id))
            return False

    def opener(key):
        opened.append((key, None))
        return FakeWindow()

    return GeneralLedgerScreen(env["service"], opener=opener, prefs=UserPrefsService(env["db"]))


def set_period(screen, date_from=F, date_to=T):
    from PySide6.QtCore import QDate

    screen.from_edit.setDate(QDate(date_from.year, date_from.month, date_from.day))
    screen.to_edit.setDate(QDate(date_to.year, date_to.month, date_to.day))


def test_screen(env, monkeypatch, tmp_path):
    from app.ui.screens import general_ledger_screen as mod

    acc, e = env["acc"], env["e"]
    opened: list = []
    screen = make_screen(env, opened)
    try:
        # بيفتح على «كل الدليل» وآخر شهرين · الأعمدة الستة الأساسيين
        f = screen.filters()
        assert f["account_ids"] is None and f["level"] is None and screen.result and screen.result["is_all"]
        assert (f["date_from"], f["date_to"]) == env["service"].default_period()
        assert screen.period_buttons.checkedButton().text() == "آخر شهرين"
        assert "كل الدليل" in screen.title_label.text() and screen.account_edit.currentData() == mod.ALL_ID
        shown = [screen.table.horizontalHeaderItem(c).text() for c in range(screen.table.columnCount())
                 if not screen.table.isColumnHidden(c)]
        assert shown == ["التاريخ", "المستند", "البيان", "مدين", "دائن", "الرصيد"]
        set_period(screen)
        res = screen.result
        assert res["groups"] == 6 and screen.cards["groups"][0].text() == "6"
        assert screen.cards["debit"][0].text() == "2,240.00" and screen.cards["diff"][1].text() == "✅ متوازن"
        rows = screen.table.rows
        assert rows[0]["kind"] == "group" and "110101" in screen.table.item(0, 0).text()
        assert screen.table.columnSpan(0, 0) == 11 and screen.table.columnSpan(1, 0) == 8
        assert screen.table.item(1, 10).text() == "700.00 مدين" and screen.table.item(2, 10).text() == "1,200.00 مدين"
        assert rows[-1]["kind"] == "grand_end" and screen.table.item(len(rows) - 1, 10).text() == "0.00"
        assert "6 حساب" in screen.count_label.text()
        # ⚙ الأعمدة: بتتحفظ للمستخدم · «البيان» ثابت · الكلام بيتنقل لأول عمود ظاهر
        screen.column_actions["party"].setChecked(True)
        assert not screen.table.isColumnHidden(7) and "party" in screen.prefs.get(mod.PREF_KEY)
        line = next(r for r, row in enumerate(screen.table.rows) if row.get("entry_id") == e["RV"]
                    and row["account_code"] == "110101")
        assert screen.table.item(line, 7).text() == "شركة النور للمقاولات"
        screen.column_actions["entry_date"].setChecked(False)
        assert screen.table.isColumnHidden(0) and screen._anchor == "doc_no"
        assert "رصيد سابق" in screen.table.item(1, 1).text() and screen.table.columnSpan(1, 1) == 7
        assert not screen.column_actions["description"].isEnabled()
        screen.set_column_visible("description", False)
        assert not screen.table.isColumnHidden(4)
        again = make_screen(env)
        try:
            assert again.visible_keys == ["doc_no", "description", "party", "debit", "credit", "balance"]
        finally:
            again.close()
            again.deleteLater()
        screen.reset_columns()
        assert screen.visible_keys == list(mod.DEFAULT_COLUMNS) and screen._anchor == "entry_date"
        # حساب رئيسي + مستوى التجميع · كذا حساب · كل الدليل
        screen.choose_accounts([acc["11"]])
        assert screen.filters()["account_ids"] == [acc["11"]] and "11" in screen.title_label.text()
        assert [r["account_code"] for r in screen.table.rows if r["kind"] == "group"] == [
            "110101", "110102", "110201", "1103"]
        screen.level_combo.setCurrentIndex(screen.level_combo.findData(3))
        assert [r["account_code"] for r in screen.table.rows if r["kind"] == "group"] == ["1101", "1102", "1103"]
        assert "تجميع بالمستوى 3" in screen.title_label.text()
        screen.level_combo.setCurrentIndex(0)
        screen.choose_accounts([acc["110201"], acc["110101"]])
        assert screen.account_edit.currentData() == mod.MULTI_ID and "2 حسابات" in screen.account_edit.text()
        assert sorted(screen.filters()["account_ids"]) == sorted([acc["110201"], acc["110101"]])
        assert screen.result["end"] == D_(1200)
        screen.account_edit.set_value(acc["110101"])                    # كتابة حساب واحد ← بيلغي «N حسابات»
        assert screen.filters()["account_ids"] == [acc["110101"]] and not screen._multi_ids
        # حساب واحد ← الكروت: رصيد أول المدة / آخر المدة
        assert screen.cards["groups"][2].text() == "رصيد أول المدة" and screen.cards["groups"][0].text() == "700.00 مدين"
        assert screen.cards["diff"][0].text() == "800.00 مدين"
        screen.choose_accounts([mod.ALL_ID, acc["110101"]])
        assert screen.filters()["account_ids"] is None and screen.result["groups"] == 6
        # الفلاتر: مركز التكلفة · الطرف · المسودات · كل شهر · البحث
        screen.cc_edit.set_value(env["cc_a"])
        assert [r["account_code"] for r in screen.table.rows if r["kind"] == "group"] == ["5202"]
        assert "مركز أ" in screen.title_label.text() and "الرصيد السابق" in screen.summary_label.text()
        screen.cc_edit.set_value(mod.ALL_ID)
        screen.party_kind_combo.setCurrentIndex(screen.party_kind_combo.findData("customer"))
        assert screen.party_edit.isEnabled() and screen.result["groups"] == 6
        screen.party_edit.set_value(env["cus"])
        assert [r["account_code"] for r in screen.table.rows if r["kind"] == "group"] == ["1103"]
        screen.refresh_screen()                                         # «تحديث» بيحافظ على الطرف المختار
        assert screen.filters()["party_id"] == env["cus"]
        screen.party_kind_combo.setCurrentIndex(screen.party_kind_combo.findData("supplier"))
        assert screen.filters()["party_id"] is None and "كل الموردين" in screen.party_edit.text()
        screen.party_kind_combo.setCurrentIndex(0)
        assert not screen.party_edit.isEnabled() and screen.filters()["party_id"] is None
        screen.drafts_check.setChecked(True)
        assert any(r.get("is_draft") for r in screen.table.rows) and "شامل المسودات" in screen.summary_label.text()
        screen.drafts_check.setChecked(False)
        screen.monthly_check.setChecked(True)
        assert any(r["kind"] == "month" for r in screen.table.rows)
        screen.monthly_check.setChecked(False)
        screen.find_edit.setText("تحويل")
        screen.run()
        assert len([r for r in screen.table.rows if r["kind"] == "line"]) == 2 and "(بحث)" in screen.count_label.text()
        screen.find_edit.clear()
        # دبل كليك ← القيد اليدوي
        line = next(r for r, row in enumerate(screen.table.rows) if row.get("entry_id") == e["TRF"])
        screen._on_double_click(line, 0)
        assert opened == [("journal_entries", None), ("load", e["TRF"])]
        # التصدير: الدفتر كله بالأعمدة اللي ظاهرة
        screen.column_actions["account"].setChecked(True)
        target = tmp_path / "gl.xlsx"
        monkeypatch.setattr(mod.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        assert target.exists() and "اتصدّر" in env["shown"][-1]
        from openpyxl import load_workbook

        ws = load_workbook(target).active
        assert [c.value for c in ws[1]] == ["التاريخ", "المستند", "الحساب", "البيان", "مدين", "دائن", "الرصيد"]
        assert "110101" in ws.cell(2, 1).value and ws.cell(3, 7).value == "700.00 مدين"
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_shows_200_lines_a_page(env, monkeypatch, tmp_path):
    """200 سطر في الصفحة، والإجماليات والتصدير على كل السطور (2026-12-22)."""
    from app.ui.screens import general_ledger_screen
    from tests.helpers import check_screen_pages

    entry(env["db"], "2026-11-20", "قيد بسطور كتير",
          [("1103", 1, 0, {"customer": env["cus"]})] * 205 + [("4101", 0, 205)])
    screen = make_screen(env)
    try:
        set_period(screen)
        check_screen_pages(screen, general_ledger_screen, monkeypatch, tmp_path)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.general_ledger.view"})
    screen = make_screen(env)
    try:
        assert screen.result is not None and not screen.export_button.isEnabled()
    finally:
        screen.close()
        screen.deleteLater()


def test_menu_and_registry(env):
    from app.services import navigation_service as nav
    from app.services import permission_registry as reg
    from app.ui.screen_registry import SCREEN_FACTORIES

    target = reg.find_target("rep", "general_ledger")
    assert target.kind == "report" and target.action_codes() == ("view", "export") and target.icon == "📒"
    assert "general_ledger" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "general_ledger")
    assert item is not None and item["module"] == "rep" and item["title"] == "دفتر الأستاذ"
