"""اختبارات «🏛 الميزانية العمومية» (المرحلة 12 — النموذج 3 «جنب بعض» + قرارات المستخدم 2026-12-13):
البنية والإجماليات والتوازن · **رصيد كل حساب = ميزان المراجعة** لنفس التاريخ · **صافي ربح السنة = قائمة الدخل** · قيد
الإقفال و☑ «بعد الإقفال» · أرباح سنين لسه ماتقفلتش على المحتجزة · مستويات التفصيل · النسب · الصلاحيات · الشاشة والإكسل
والدبل كليك (دفتر الأستاذ وقائمة الدخل).

البيانات (كلها وهمية — حسابات اختبار من غير طرف: «22 / 2201» قرض طويل الأجل · «36» مسحوبات):
* 2025-01-01 رأس مال افتتاحي 50,000 (34) · 2025-06-01 بيع 1,000 (ربح 2025 — بيتقفل في اختبار الإقفال).
* 2026: بنك 20,000 من الخزنة · عربية 30,000 (10,000 بنك + 20,000 أوراق دفع) · بيع بأوراق قبض 15,000 · مخزون 8,000
  بأوراق دفع · تكلفة 5,000 · إيجار 2,000 · إهلاك العربية 1,500 · مسحوبات 3,000 · قرض 40,000 · مسودة 999 (برّه) ·
  و2027-01-05 بيع 50 (برّه).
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
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.balance_sheet_service import BalanceSheetService, visible_rows
from app.services.errors import PermissionDenied
from app.services.income_statement_service import IncomeStatementService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.trial_balance_service import TrialBalanceService
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages

D_ = Decimal
D = dt.date
Y0, Y1 = D(2026, 1, 1), D(2026, 12, 31)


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
    account(db, "22", "خصوم طويلة الأجل", "2", "liability", "cr", "noncurrent", leaf=False)
    account(db, "2201", "قرض البنك (5 سنين)", "22", "liability", "cr", "noncurrent")
    account(db, "36", "مسحوبات شخصية", "3", "equity", "dr", "equity")
    entry(db, "2025-01-01", "رأس المال", [("110101", 50000, 0), ("34", 0, 50000)])
    entry(db, "2025-06-01", "بيع قديم", [("110101", 1000, 0), ("4101", 0, 1000)])
    entry(db, "2026-01-10", "إيداع", [("110201", 20000, 0), ("110101", 0, 20000)])
    entry(db, "2026-02-01", "عربية", [("1202", 30000, 0), ("110201", 0, 10000), ("2102", 0, 20000)])
    entry(db, "2026-02-10", "بيع بأوراق قبض", [("1104", 15000, 0), ("4101", 0, 15000)])
    entry(db, "2026-03-01", "مخزون", [("1105", 8000, 0), ("2102", 0, 8000)])
    entry(db, "2026-03-01", "تكلفة المبيعات", [("51", 5000, 0), ("1105", 0, 5000)])
    entry(db, "2026-04-02", "إيجار", [("5202", 2000, 0), ("110101", 0, 2000)])
    entry(db, "2026-06-30", "إهلاك العربية", [("5203", 1500, 0), ("120903", 0, 1500)])
    entry(db, "2026-07-01", "مسحوبات", [("36", 3000, 0), ("110101", 0, 3000)])
    entry(db, "2026-08-01", "قرض", [("110201", 40000, 0), ("2201", 0, 40000)])
    entry(db, "2026-12-09", "بيع (مسودة)", [("110101", 999, 0), ("4101", 0, 999)], post=False)
    entry(db, "2027-01-05", "بيع يناير", [("110101", 50, 0), ("4101", 0, 50)])
    yield {"db": db, "service": BalanceSheetService(db), "shown": shown, "prefs": UserPrefsService(db)}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def account(db, code, name, parent, kind, nature, cls, leaf=True):
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, classification) "
               "VALUES (%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), %s, %s, %s, %s)",
               [code, name, parent, leaf, kind, nature, cls])


def entry(db, d, desc, lines, post=True):
    """قيد يدوي بالـ SQL — السطر: (حساب، مدين، دائن)."""
    year = one(db, "SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date", d)
    eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, %s, %s) "
                  "RETURNING id", d, year, desc)
    for n, (code, dr, cr) in enumerate(lines, start=1):
        db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit) "
                   "VALUES (%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), %s, %s)", [eid, n, code, dr, cr])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def leaf_amounts(res):
    """رصيد كل حساب فرعي في الميزانية (بإشارة الجانب)."""
    return {r["code"]: r["amount"] for r in res["rows"] if r["kind"] in ("group", "account") and r["is_leaf"]}


def tb_amounts(db, as_of, include_closing=False):
    """رصيد كل حساب ميزانية فرعي في ميزان المراجعة (من أول السنة لحد التاريخ) بنفس الإشارة + صافي ربح الفترة."""
    svc = TrialBalanceService(db)
    tb = svc.trial_balance(svc.year_start(as_of), as_of, level="leaf", include_closing=include_closing)
    out, profit = {}, D_(0)
    for r in tb["accounts"]:
        end = D_(r["end"])
        if r["account_type"] in ("revenue", "expense"):
            profit += D_(r["credit"]) - D_(r["debit"])
        elif abs(end) >= D_("0.005"):
            out[r["code"]] = end if r["account_type"] == "asset" else -end
    return out, profit


# ---- الخدمة ----------------------------------------------------------------
def test_structure_totals_and_balance(env):
    res = env["service"].statement(Y1)
    t = res["totals"]
    assert (t["ca"], t["nca"], t["assets"]) == (D_(94000), D_(28500), D_(122500))
    assert (t["cl"], t["ncl"], t["liab"]) == (D_(28000), D_(40000), D_(68000))
    assert (t["profit"], t["eq"], t["le"]) == (D_(6500), D_(54500), D_(122500))
    assert res["balanced"] and t["diff"] == 0 and t["wc"] == D_(66000)
    assert (t["inventory"], t["cash"]) == (D_(3000), D_(76000))
    assert res["carried"] == D_(1000) and res["accounts"] == 11
    assert res["year_start"] == Y0 and res["profit_name"] == "صافي ربح سنة 2026"
    kinds = lambda side: [(r["kind"], r["code"] or r["name"]) for r in res["rows"]  # noqa: E731
                          if r["side"] == side and r["kind"] != "account"]
    assert kinds("assets") == [
        ("section", "الأصول المتداولة"), ("group", "1101"), ("group", "1102"), ("group", "1104"), ("group", "1105"),
        ("section_total", "إجمالي الأصول المتداولة"),
        ("section", "الأصول غير المتداولة"), ("group", "1202"), ("group", "1209"),
        ("section_total", "إجمالي الأصول غير المتداولة"), ("grand", "إجمالي الأصول")]
    assert kinds("le") == [
        ("section", "الخصوم المتداولة"), ("group", "2102"), ("section_total", "إجمالي الخصوم المتداولة"),
        ("section", "الخصوم طويلة الأجل"), ("group", "2201"), ("section_total", "إجمالي الخصوم طويلة الأجل"),
        ("subtotal", "إجمالي الخصوم"),
        ("section", "حقوق الملكية"), ("group", "33"), ("group", "34"), ("group", "36"),
        ("profit", "صافي ربح سنة 2026"), ("section_total", "إجمالي حقوق الملكية"),
        ("grand", "إجمالي الخصوم وحقوق الملكية")]
    groups = {r["code"]: r for r in res["rows"] if r["kind"] == "group"}
    # مجمع الإهلاك تحت الأصول الثابتة والمسحوبات تحت حقوق الملكية بالسالب · المحتجزة فيها ربح 2025 (لسه ماتقفلش)
    assert groups["1209"]["amount"] == D_(-1500) and groups["36"]["amount"] == D_(-3000)
    assert groups["33"]["amount"] == D_(1000) == groups["33"]["carried"]
    assert groups["1101"]["has_children"] and not groups["1104"]["has_children"]
    assert groups["1102"]["pct"] == D_("40.8") and groups["1209"]["pct"] == D_("-1.2")
    under = [r["code"] for r in res["rows"] if r["kind"] == "account" and r["group"] == groups["1209"]["group"]]
    assert under == ["120903"]
    acc = {r["code"]: r for r in res["rows"] if r["kind"] == "account"}
    assert acc["110101"]["amount"] == D_(26000) and acc["110201"]["amount"] == D_(50000)
    assert "110102" not in acc                                           # رصيده صفر مابيظهرش


def test_matches_trial_balance_and_income_statement(env):
    db, svc = env["db"], env["service"]
    income = IncomeStatementService(db)
    for as_of in (Y1, D(2026, 3, 1), D(2026, 6, 30), D(2025, 12, 31), D(2025, 3, 31), D(2027, 1, 31)):
        res = svc.statement(as_of)
        tb, profit = tb_amounts(db, as_of)
        assert leaf_amounts(res) == tb, as_of
        assert res["totals"]["profit"] == profit, as_of
        ys = svc.year_start(as_of)
        assert res["totals"]["profit"] == income.statement(ys, as_of)["final"], as_of
        assert res["balanced"], as_of
    assert svc.statement(D(2027, 1, 31))["totals"]["profit"] == D_(50)
    assert svc.statement(D(2024, 12, 31))["accounts"] == 0
    # «في تاريخ» = آخر الشهر ده · التواريخ السريعة
    assert svc.default_date(D(2026, 12, 13)) == Y1 and svc.default_date(D(2026, 2, 5)) == D(2026, 2, 28)
    q = svc.quick_dates(D(2026, 12, 13))
    assert q == {"today": D(2026, 12, 13), "month_end": Y1, "last_month_end": D(2026, 11, 30),
                 "last_year_end": D(2025, 12, 31)}
    assert svc.statement(D(2026, 6, 30))["profit_name"] == "صافي ربح السنة الحالية 2026 (من أول السنة)"


def test_year_closing_and_after_closing(env):
    from app.services.year_closing_service import YearClosingService

    db, svc = env["db"], env["service"]
    before = svc.statement(D(2025, 12, 31))
    assert before["totals"]["profit"] == D_(1000) and before["profit_name"] == "صافي ربح سنة 2025"
    YearClosingService(db).close_year(one(db, "SELECT id FROM core.fiscal_years WHERE year_code = '2025'"))
    # من غير قيد الإقفال (الافتراضي): نفس الشكل — ربح 2025 سطر لوحده
    res = svc.statement(D(2025, 12, 31))
    assert res["totals"]["profit"] == D_(1000) and "33" not in leaf_amounts(res)
    assert leaf_amounts(res) == tb_amounts(db, D(2025, 12, 31))[0]
    # بعد الإقفال: الربح جوه المحتجزة — والإجمالي واحد
    after = svc.statement(D(2025, 12, 31), include_closing=True)
    assert after["totals"]["profit"] == 0 and leaf_amounts(after)["33"] == D_(1000)
    assert not [r for r in after["rows"] if r["kind"] == "profit"]
    assert after["totals"]["le"] == res["totals"]["le"] == D_(51000) and after["balanced"]
    assert leaf_amounts(after) == tb_amounts(db, D(2025, 12, 31), include_closing=True)[0]
    # السنة اللي بعدها: المحتجزة = 1,000 في الحالتين (من الإقفال أو من «أرباح سنين لسه ماتقفلتش»)
    for closing in (False, True):
        r26 = svc.statement(Y1, include_closing=closing)
        assert leaf_amounts(r26)["33"] == D_(1000) and r26["totals"]["eq"] == D_(54500) and r26["balanced"]
        assert leaf_amounts(r26) == tb_amounts(db, Y1, include_closing=closing)[0]
        assert r26["carried"] == (0 if closing else D_(1000))


def test_levels(env):
    res = env["service"].statement(Y1)
    assert [r["name"] for r in visible_rows(res, "assets", 1)] == [
        "إجمالي الأصول المتداولة", "إجمالي الأصول غير المتداولة", "إجمالي الأصول"]
    assert [r["name"] for r in visible_rows(res, "le", 1)] == [
        "إجمالي الخصوم المتداولة", "إجمالي الخصوم طويلة الأجل", "إجمالي الخصوم", "إجمالي حقوق الملكية",
        "إجمالي الخصوم وحقوق الملكية"]
    two = visible_rows(res, "assets", 2)
    assert not [r for r in two if r["kind"] == "account"] and all(r["side"] == "assets" for r in two)
    g1101 = next(r for r in two if r["code"] == "1101")
    opened = visible_rows(res, "assets", 2, {g1101["group"]})
    assert [r["code"] for r in opened if r["kind"] == "account"] == ["110101"]
    assert next(r for r in opened if r["code"] == "1101")["open"]
    three = visible_rows(res, "assets", 3)
    assert [r["code"] for r in three if r["kind"] == "account"] == ["110101", "110201", "120903"]
    assert next(r for r in visible_rows(res, "le", 2) if r["kind"] == "profit")["amount"] == D_(6500)


def test_ratios_and_loss(env):
    db, svc = env["db"], env["service"]
    r = {x["key"]: x["value"] for x in svc.statement(Y1)["ratios"]}
    assert r == {"current": D_("3.36"), "quick": D_("3.25"), "cash": D_("2.71"), "debt": D_("55.5"),
                 "equity": D_("44.5")}
    # قبل أي خصوم متداولة ← النسب «—»
    early = {x["key"]: x["value"] for x in svc.statement(D(2026, 1, 31))["ratios"]}
    assert early["current"] is None and early["quick"] is None and early["debt"] == 0
    # خسارة السنة
    entry(db, "2026-12-30", "مصروف كبير", [("5202", 10000, 0), ("110201", 0, 10000)])
    res = svc.statement(Y1)
    assert res["totals"]["profit"] == D_(-3500) and res["profit_loss"] and res["balanced"]
    assert res["profit_name"] == "صافي خسارة سنة 2026"
    assert next(x for x in res["rows"] if x["kind"] == "profit")["loss"]


def test_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False}, set())
    with pytest.raises(PermissionDenied):
        env["service"].statement(Y1)
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.balance_sheet.%%'")}
    assert codes == {"rep.balance_sheet.view", "rep.balance_sheet.export"}


# ---- الشاشة ----------------------------------------------------------------
class FakeWindow:
    def __init__(self, opened):
        self.opened = opened

    def show_account(self, *args, **kwargs):
        self.opened.append(("show_account", args, kwargs))

    def show_period(self, *args, **kwargs):
        self.opened.append(("show_period", args, kwargs))


def make_screen(env, opened=None):
    from app.ui.screens.balance_sheet_screen import BalanceSheetScreen

    opened = opened if opened is not None else []

    def opener(key):
        opened.append((key,))
        return FakeWindow(opened)

    return BalanceSheetScreen(env["service"], opener=opener, prefs=env["prefs"], today=D(2026, 12, 13))


def shown(screen, table=None):
    table = table or screen.table
    return [screen.COLUMNS[c][0] for c in range(table.columnCount()) if not table.isColumnHidden(c)]


def text(screen, table, r, key):
    item = table.item(r, screen.column_keys().index(key))
    return item.text() if item is not None else ""


def find(table, **kw):
    return next(i for i, r in enumerate(table.rows) if all(r.get(k) == v for k, v in kw.items()))


def test_screen(env, tmp_path, monkeypatch):
    from app.ui.screens import balance_sheet_screen as mod

    opened: list = []
    screen = make_screen(env, opened)
    try:
        assets, le = screen.table, screen.le_table
        # بيفتح على آخر الشهر ده · الحسابات الرئيسية · من غير عمود النسبة (النموذج 3) · من غير قيد الإقفال
        assert screen.filters() == {"as_of": Y1, "include_closing": False}
        assert screen.date_buttons.checkedButton().text() == "آخر الشهر ده"
        assert screen.level_buttons.checkedButton().text() == "الحسابات الرئيسية" and screen.level == 2
        assert shown(screen) == shown(screen, le) == ["code", "name", "amount"] and not screen.pct_check.isChecked()
        assert not screen.new_button.isVisible() and not screen.search.isVisibleTo(screen)
        assert assets.horizontalHeaderItem(1).text() == "🏦 الأصول"
        assert le.horizontalHeaderItem(1).text() == "📄 الخصوم وحقوق الملكية"
        assert le.horizontalHeaderItem(2).text() == "في 31-12-2026"
        assert all(r["side"] == "assets" for r in assets.rows) and all(r["side"] == "le" for r in le.rows)
        r1209 = find(assets, code="1209")
        assert text(screen, assets, r1209, "amount") == "(1,500.00)"
        grand = find(assets, kind="grand")
        assert text(screen, assets, grand, "code") == "إجمالي الأصول" and text(screen, assets, grand, "amount") == \
            "122,500.00"
        assert text(screen, le, find(le, kind="grand"), "amount") == "122,500.00"
        assert text(screen, le, find(le, kind="profit"), "name") == "📊 صافي ربح سنة 2026"
        assert screen.cards["assets"][1].text() == "122,500.00" and screen.cards["liab"][1].text() == "68,000.00"
        assert screen.cards["eq"][1].text() == "54,500.00" and "منها ربح السنة 6,500.00" in screen.cards["eq"][2].text()
        assert screen.cards["wc"][1].text() == "66,000.00" and "نسبة التداول 3.36" in screen.cards["wc"][2].text()
        assert "✔ متوازنة" in screen.balance_label.text()
        assert screen.ratio_labels["quick"][1].text() == "3.25" and screen.ratio_labels["debt"][1].text() == "55.5%"
        assert "أرباح سنين لسه ماتقفلتش 1,000.00" in screen.count_label.text()
        # ▸ يفتح الفرعي من غير ما يقرا من القاعدة تاني
        calls: list = []
        real_statement = screen.service.statement
        screen.service.statement = lambda **kw: calls.append(kw)
        r1101 = find(assets, code="1101")
        assert text(screen, assets, r1101, "name").startswith("▸")
        screen._on_click(assets, r1101, 1)
        assert [r["code"] for r in assets.rows if r["kind"] == "account"] == ["110101"]
        assert text(screen, assets, r1101, "name").startswith("▾") and not calls
        screen._on_click(assets, r1101, 1)
        assert not [r for r in assets.rows if r["kind"] == "account"]
        screen.set_level(3)
        assert len([r for r in assets.rows if r["kind"] == "account"]) == 3 and not calls
        screen.set_level(1)
        assert len(assets.rows) == 3 and len(le.rows) == 5
        screen.set_level(2)
        screen.service.statement = real_statement
        # الدبل كليك: حساب = دفتر الأستاذ من أول السنة · صافي ربح السنة = قائمة الدخل بنفس الفترة
        screen._on_double_click(assets, find(assets, code="1102"), 1)
        acc_1102 = one(env["db"], "SELECT id FROM acc.accounts WHERE code = '1102'")
        assert opened[-2:] == [("general_ledger",), ("show_account", (acc_1102, Y0, Y1), {})]
        screen._on_double_click(le, find(le, kind="profit"), 1)
        assert opened[-2:] == [("income_statement",), ("show_period", (Y0, Y1), {})]
        screen._on_double_click(le, find(le, kind="section"), 1)
        assert len(opened) == 4
        # ☑ % = عمود النسبة في ⚙ (في الجدولين · وبيتحفظ للمستخدم)
        screen.pct_check.setChecked(True)
        assert shown(screen) == shown(screen, le) == ["code", "name", "amount", "pct"]
        assert env["prefs"].get_safe("balance_sheet.columns") == ["code", "name", "amount", "pct"]
        assert text(screen, assets, find(assets, code="1102"), "pct") == "40.8%"
        screen.set_column_visible("code", False)
        assert text(screen, le, find(le, kind="grand"), "name") == "إجمالي الخصوم وحقوق الملكية"
        screen.reset_columns()
        assert shown(screen) == ["code", "name", "amount"] and not screen.pct_check.isChecked()
        # تاريخ سريع · ☑ بعد الإقفال
        next(c for c in screen.date_buttons.buttons() if c.property("value") == "last_year_end").click()
        assert screen.result["as_of"] == D(2025, 12, 31) and screen.cards["assets"][1].text() == "51,000.00"
        assert screen.date_buttons.checkedButton().text() == "آخر السنة اللي فاتت"
        screen.closing_check.setChecked(True)
        assert screen.result["include_closing"] and "بعد قيد إقفال السنة" in screen.summary_label.text()
        screen.closing_check.setChecked(False)
        screen.set_date(Y1)
        # الإكسل: الأصول ثم الخصوم وحقوق الملكية + التوازن والنسب
        path = tmp_path / "bs.xlsx"
        monkeypatch.setattr(mod.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(path), ""))
        screen.export_excel()
        from openpyxl import load_workbook

        ws = load_workbook(path).active
        values = [[c.value for c in row] for row in ws.iter_rows()]
        assert values[0] == ["الكود", "البند", "المبلغ (بالجنيه)"]
        assert values[1] == ["🏦 الأصول", None, None]
        assert ["1209", "مجمع الإهلاك", "(1,500.00)"] in values
        assert ["إجمالي الأصول", None, "122,500.00"] in values
        assert ["📄 الخصوم وحقوق الملكية", None, None] in values
        assert [None, "صافي ربح سنة 2026", "6,500.00"] in values
        assert ["⚖ الأصول = الخصوم + حقوق الملكية", None, "✔ متوازنة"] in values
        assert ["نسبة التداول (الأصول المتداولة ÷ الخصوم المتداولة)", None, "3.36"] in values
        assert env["shown"][-1] == "اتصدّرت الميزانية العمومية."
    finally:
        screen.close()
        screen.deleteLater()


def test_income_statement_show_period(env):
    from app.ui.screens.income_statement_screen import IncomeStatementScreen

    screen = IncomeStatementScreen(IncomeStatementService(env["db"]), opener=lambda _k: None, prefs=env["prefs"],
                                   today=D(2026, 12, 13))
    try:
        screen.show_period(Y0, D(2026, 6, 30))
        f = screen.filters()
        assert (f["date_from"], f["date_to"]) == (Y0, D(2026, 6, 30)) and f["cost_center_id"] is None
        assert screen.result["final"] == env["service"].statement(D(2026, 6, 30))["totals"]["profit"] == D_(6500)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.balance_sheet.view"})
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

    target = reg.find_target("rep", "balance_sheet")
    assert target.kind == "report" and target.action_codes() == ("view", "export") and target.icon == "🏛"
    assert "balance_sheet" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "balance_sheet")
    assert item is not None and item["module"] == "rep" and item["title"] == "الميزانية العمومية"
    group = next(g for g in reg.section("rep").groups if any(t.code == "balance_sheet" for t in g.targets))
    assert group.title == "القوائم المالية" and [t.code for t in group.targets] == [
        "income_statement", "balance_sheet", "cash_flow", "equity_statement", "trial_balance_report"]


@pytest.mark.parametrize("loss", ["revoke", "disable", "relogin"])
def test_sec01_both_sides(env, remote_reader, loss):
    db = env["db"]
    account(db, "2202", "قروض", "22", "liability", "cr", "noncurrent", leaf=False)
    account(db, "220201", "قرض فرعي", "2202", "liability", "cr", "noncurrent")
    entry(db, "2026-08-02", "قرض", [("110201", 3210, 0), ("220201", 0, 3210)])
    view = "rep.balance_sheet.view"
    revoke = remote_reader(view)
    screen = make_screen(env)
    try:
        screen.set_level(3)
        assert any(row.get("code") == "220201" for row in screen.le_table.rows)
        screen.set_level(2)
        assert all(row.get("code") != "220201" for row in screen.le_table.rows)
        if loss == "relogin":
            assert AuthService(db).login("reader4", "pw").ok
        else:
            revoke(view if loss == "revoke" else None)
        screen.set_level(3)
        assert not screen.table.rows and not screen.le_table.rows and screen.result is None
        assert not screen.balance_label.text() and not screen.summary_label.text()
        assert all(value.text() == "—" for _, value, _, _ in screen.cards.values())
        assert all(value.text() == "—" for _, value in screen.ratio_labels.values())
    finally:
        screen.deleteLater()
