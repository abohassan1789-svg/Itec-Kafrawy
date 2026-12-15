"""اختبارات «📊 قائمة الدخل» (المرحلة 12 — النموذج 1 «القايمة الكلاسيكية» + قرارات المستخدم 2026-12-13):
البنية والإجماليات من التصنيف في الدليل · **صافي الربح = ميزان المراجعة** لنفس الفترة · قيد إقفال السنة مابيدخلش ·
المسودات والفترات التانية برّه · فلتر مركز التكلفة (وكل اللي تحته) وأمر التوريد · فروق العملة المحققة وغير المحققة جنب
بعض · ضريبة الدخل (الدور ``income_tax`` — ``0073``) · مستويات التفصيل · الصلاحيات · الشاشة والإكسل والدبل كليك.

البيانات (كلها وهمية — مركزين تكلفة «أ» و«ب» تحت «مراكز الاختبار» وأمر توريد PRJ-I):
* 2025-12-20 بيع قديم 1,000 (سنة 2025 — بتتقفل في اختبار الإقفال).
* 2026: مبيعات بضاعة 10,000 (أمر التوريد · «ب») · خدمات 2,000 · مردودات 500 (أمر التوريد) · تكلفة 6,000 (أمر التوريد)
  · مرتبات 1,200 و إيجار 300 («أ») · نقل 250 (أمر التوريد · «ب») · فروق عملة محققة +80 / −30 · غير محققة +50 / −20 ·
  خصم مكتسب 40 · مصاريف بنكية 15 · مسودة كهرباء 70 (برّه) — و2027-01-05 بيع 50 (برّه).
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
from app.services.errors import BusinessError, PermissionDenied
from app.services.income_statement_service import IncomeStatementService, end_of_month, visible_rows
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
    root_cc = one(db, "INSERT INTO acc.cost_centers (code, name_ar, is_leaf) VALUES ('9', 'مراكز الاختبار', false) "
                      "RETURNING id")
    cc_a = one(db, "INSERT INTO acc.cost_centers (code, name_ar, parent_id) VALUES ('91', 'مركز أ', %s) RETURNING id",
               root_cc)
    cc_b = one(db, "INSERT INTO acc.cost_centers (code, name_ar, parent_id) VALUES ('92', 'مركز ب', %s) RETURNING id",
               root_cc)
    prj = one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code) "
                  "VALUES ('PRJ-I', 'توريد المصنع', %s, 'EGP') RETURNING id", cc_b)
    p = {"prj": prj, "cc": cc_b}
    entry(db, "2025-12-20", "بيع قديم", [("110101", 1000, 0), ("4101", 0, 1000)])
    entry(db, "2026-02-10", "مبيعات بضاعة", [("110201", 10000, 0), ("4101", 0, 10000, p)])
    entry(db, "2026-02-11", "تركيبات", [("110101", 2000, 0), ("4102", 0, 2000)])
    entry(db, "2026-03-01", "مردودات", [("42", 500, 0, p), ("110101", 0, 500)])
    entry(db, "2026-03-01", "تكلفة المبيعات", [("51", 6000, 0, p), ("110201", 0, 6000)])
    entry(db, "2026-04-01", "مرتبات", [("5201", 1200, 0, {"cc": cc_a}), ("110101", 0, 1200)])
    entry(db, "2026-04-02", "إيجار", [("5202", 300, 0, {"cc": cc_a}), ("110101", 0, 300)])
    entry(db, "2026-05-01", "نقل", [("5301", 250, 0, p), ("110101", 0, 250)])
    entry(db, "2026-06-01", "فروق محققة", [("110201", 80, 0), ("4301", 0, 80), ("5401", 30, 0), ("110201", 0, 30)])
    entry(db, "2026-06-30", "إعادة تقييم", [("110201", 50, 0), ("4304", 0, 50), ("5404", 20, 0), ("110101", 0, 20)])
    entry(db, "2026-07-01", "خصم مكتسب", [("110101", 40, 0), ("4302", 0, 40)])
    entry(db, "2026-07-02", "مصاريف بنكية", [("5402", 15, 0), ("110201", 0, 15)])
    entry(db, "2026-12-09", "كهرباء (مسودة)", [("5203", 70, 0, {"cc": cc_a}), ("110101", 0, 70)], post=False)
    entry(db, "2027-01-05", "بيع يناير", [("110101", 50, 0), ("4101", 0, 50)])
    yield {"db": db, "service": IncomeStatementService(db), "cc_a": cc_a, "cc_b": cc_b, "root_cc": root_cc,
           "prj": prj, "shown": shown, "prefs": UserPrefsService(db)}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def entry(db, d, desc, lines, post=True):
    """قيد يدوي بالـ SQL — السطر: (حساب، مدين، دائن، [{"cc", "prj"}])."""
    year = one(db, "SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date", d)
    eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, %s, %s) "
                  "RETURNING id", d, year, desc)
    for n, line in enumerate(lines, start=1):
        code, dr, cr, *rest = line
        dims = rest[0] if rest else {}
        db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, cost_center_id, "
                   "project_id) VALUES (%s, %s, (SELECT id FROM acc.accounts WHERE code = %s), %s, %s, %s, %s)",
                   [eid, n, code, dr, cr, dims.get("cc"), dims.get("prj")])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def tb_profit(db, date_from, date_to, include_closing=False):
    """صافي الربح من ميزان المراجعة = دائن − مدين لحسابات الإيرادات والمصروفات الفرعية في الفترة."""
    tb = TrialBalanceService(db).trial_balance(date_from, date_to, level="leaf", show_zero=True,
                                               include_closing=include_closing)
    return sum((D_(r["credit"]) - D_(r["debit"]) for r in tb["accounts"]
                if r["account_type"] in ("revenue", "expense")), D_(0))


def by_code(res, kind=None):
    return {r["code"]: r for r in res["rows"] if r["code"] and (kind is None or r["kind"] == kind)}


# ---- الخدمة ----------------------------------------------------------------
def test_structure_and_totals(env):
    res = env["service"].statement(Y0, Y1)
    t = res["totals"]
    assert (t["sales"], t["returns"], t["ns"]) == (D_(12000), D_(-500), D_(11500))
    assert (t["cogs"], t["gp"]) == (D_(-6000), D_(5500))
    assert (t["opex"], t["op"]) == (D_(-1750), D_(3750))
    assert (t["other"], t["np"]) == (D_(105), D_(3855))
    assert not res["has_tax"] and res["final"] == D_(3855) and not res["loss"] and res["accounts"] == 13
    assert res["margins"] == {"gp": D_("47.8"), "np": D_("33.5"), "opex": D_("15.2")}
    kinds = [(r["kind"], r["code"] or r["name"]) for r in res["rows"] if r["kind"] != "account"]
    assert kinds == [
        ("section", "الإيرادات"), ("group", "41"), ("group", "42"), ("subtotal", "صافي المبيعات"),
        ("section", "تكلفة المبيعات"), ("group", "51"), ("section_total", "تكلفة المبيعات"),
        ("subtotal", "مجمل الربح"),
        ("section", "المصروفات التشغيلية"), ("group", "52"), ("group", "53"),
        ("section_total", "المصروفات التشغيلية"), ("subtotal", "ربح التشغيل"),
        ("section", "إيرادات ومصروفات أخرى"), ("group", "43"), ("group", "54"),
        ("section_total", "إيرادات ومصروفات أخرى (بالصافي)"), ("net", "صافي الربح (قبل الضرايب)")]
    groups = by_code(res, "group")
    assert {k: groups[k]["amount"] for k in groups} == {
        "41": D_(12000), "42": D_(-500), "51": D_(-6000), "52": D_(-1500), "53": D_(-250), "43": D_(170),
        "54": D_(-65)}
    assert groups["41"]["pct"] == D_("104.3") and groups["42"]["pct"] == D_("-4.3")
    assert groups["42"]["is_leaf"] and not groups["42"]["has_children"] and groups["41"]["has_children"]
    # الفرعي تحت كل مجموعة · فروق العملة المحققة وغير المحققة جنب بعض (قبل باقي الحسابات)
    under = lambda g: [r["code"] for r in res["rows"] if r["kind"] == "account" and r["group"].endswith(  # noqa: E731
        f":{groups[g]['account_id']}")]
    assert under("41") == ["4101", "4102"] and under("52") == ["5201", "5202"]
    assert under("43") == ["4301", "4304", "4302"] and under("54") == ["5401", "5404", "5402"]
    acc = by_code(res, "account")
    assert acc["4301"]["fx"] == "real" and acc["4304"]["fx"] == "unreal" and acc["4302"]["fx"] is None
    assert acc["5203"] if "5203" in acc else True                     # المسودة برّه
    assert "5203" not in acc and acc["4101"]["amount"] == D_(10000)


def test_matches_trial_balance(env):
    db, svc = env["db"], env["service"]
    for f, t in ((Y0, Y1), (D(2026, 3, 1), D(2026, 6, 30)), (D(2025, 1, 1), D(2027, 12, 31)),
                 (D(2026, 6, 1), D(2026, 6, 1))):
        assert svc.statement(f, t)["totals"]["np"] == tb_profit(db, f, t), (f, t)
    assert svc.statement(D(2027, 1, 1), D(2027, 12, 31))["totals"]["np"] == D_(50)
    assert svc.statement(D(2026, 12, 1), D(2026, 12, 31))["accounts"] == 0       # المسودة مش داخلة
    # الفترة الافتراضية: من أول السنة المالية لحد آخر الشهر ده
    assert svc.default_period(D(2026, 12, 13)) == (Y0, Y1)
    assert svc.default_period(D(2026, 2, 5)) == (Y0, D(2026, 2, 28))
    assert end_of_month(D(2026, 12, 5)) == Y1 and svc.statement(D(2026, 12, 31), Y0)["date_from"] == Y0


def test_year_closing_entry_excluded(env):
    from app.services.year_closing_service import YearClosingService

    db, svc = env["db"], env["service"]
    year_2025 = one(db, "SELECT id FROM core.fiscal_years WHERE year_code = '2025'")
    YearClosingService(db).close_year(year_2025)
    assert one(db, "SELECT count(*) FROM acc.journal_entries WHERE source_type = 'year_closing' "
                   "AND status = 'posted'") == 1
    res = svc.statement(D(2025, 1, 1), D(2025, 12, 31))
    assert res["totals"]["np"] == D_(1000) == tb_profit(db, D(2025, 1, 1), D(2025, 12, 31))
    assert tb_profit(db, D(2025, 1, 1), D(2025, 12, 31), include_closing=True) == 0      # بالإقفال = صفر
    assert svc.statement(D(2025, 1, 1), D(2026, 12, 31))["totals"]["np"] == D_(4855)


def test_cost_center_and_project_filters(env):
    svc = env["service"]
    a = svc.statement(Y0, Y1, cost_center_id=env["cc_a"])
    assert a["totals"]["np"] == D_(-1500) and a["loss"] and a["totals"]["ns"] == 0 and a["margins"]["np"] is None
    assert [r["name"] for r in a["rows"] if r["kind"] == "net"] == ["صافي الخسارة (قبل الضرايب)"]
    root = svc.statement(Y0, Y1, cost_center_id=env["root_cc"])           # المركز وكل اللي تحته
    assert root["totals"]["np"] == D_(-1500 + 10000 - 500 - 6000 - 250)
    b = svc.statement(Y0, Y1, project_id=env["prj"])
    assert (b["totals"]["ns"], b["totals"]["gp"], b["totals"]["np"]) == (D_(9500), D_(3500), D_(3250))
    assert svc.statement(Y0, Y1, cost_center_id=env["cc_b"], project_id=env["prj"])["totals"]["np"] == D_(3250)
    assert svc.statement(Y0, Y1, cost_center_id=env["cc_a"], project_id=env["prj"])["accounts"] == 0
    with pytest.raises(BusinessError, match="مركز التكلفة"):
        svc.statement(Y0, Y1, cost_center_id=999999)
    with pytest.raises(BusinessError, match="أمر التوريد"):
        svc.statement(Y0, Y1, project_id=999999)


def test_fx_strip(env):
    fx = env["service"].statement(Y0, Y1)["fx"]
    assert (fx["real"]["gain"], fx["real"]["loss"], fx["real"]["net"]) == (D_(80), D_(-30), D_(50))
    assert (fx["unreal"]["gain"], fx["unreal"]["loss"], fx["unreal"]["net"]) == (D_(50), D_(-20), D_(30))
    assert fx["net"] == D_(80) and fx["any"]
    assert [a["code"] for a in fx["real"]["accounts"]] == ["4301", "5401"]
    assert [a["code"] for a in fx["unreal"]["accounts"]] == ["4304", "5404"]
    assert not env["service"].statement(D(2026, 1, 1), D(2026, 2, 28))["fx"]["any"]


def test_income_tax_role(env):
    db, svc = env["db"], env["service"]
    assert one(db, "SELECT account_type FROM acc.account_roles WHERE code = 'income_tax'") == "expense"
    assert not svc.statement(Y0, Y1)["has_tax"]
    parent = one(db, "SELECT id FROM acc.accounts WHERE code = '54'")
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, classification, "
               "role_code) VALUES ('5409', 'ضريبة الدخل', %s, true, 'expense', 'dr', 'finance_exp', 'income_tax')",
               [parent])
    assert not svc.statement(Y0, Y1)["has_tax"]                         # حساب من غير قيود = قبل الضرايب
    entry(db, "2026-12-31", "ضريبة الدخل", [("5409", 500, 0), ("110201", 0, 500)])
    res = svc.statement(Y0, Y1)
    t = res["totals"]
    assert res["has_tax"] and (t["np"], t["tax"], t["npat"]) == (D_(3855), D_(-500), D_(3355))
    assert res["final"] == D_(3355) == tb_profit(db, Y0, Y1)
    tail = [(r["kind"], r["code"] or r["name"]) for r in res["rows"]][-6:]
    assert tail == [("section_total", "إيرادات ومصروفات أخرى (بالصافي)"), ("subtotal", "صافي الربح قبل الضرايب"),
                    ("section", "ضريبة الدخل"), ("group", "5409"), ("section_total", "ضريبة الدخل"),
                    ("net", "صافي الربح بعد الضرايب")]
    assert "5409" not in [r["code"] for r in res["rows"] if r.get("group", "").startswith("other:")]


def test_levels(env):
    res = env["service"].statement(Y0, Y1)
    one_ = visible_rows(res, 1)
    assert [r["name"] for r in one_] == ["صافي المبيعات", "تكلفة المبيعات", "مجمل الربح", "المصروفات التشغيلية",
                                          "ربح التشغيل", "إيرادات ومصروفات أخرى (بالصافي)",
                                          "صافي الربح (قبل الضرايب)"]
    two = visible_rows(res, 2)
    assert not [r for r in two if r["kind"] in ("account", "section_total")]
    g41 = next(r for r in two if r["code"] == "41")
    opened = visible_rows(res, 2, {g41["group"]})
    assert [r["code"] for r in opened if r["kind"] == "account"] == ["4101", "4102"]
    assert next(r for r in opened if r["code"] == "41")["open"]
    three = visible_rows(res, 3)
    assert len([r for r in three if r["kind"] == "account"]) == 11      # كل الفرعي تحت المجموعات
    empty = env["service"].statement(D(2026, 12, 1), D(2026, 12, 31))
    assert [r["kind"] for r in visible_rows(empty, 2)] == ["subtotal", "subtotal", "subtotal", "net"]


def test_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False}, set())
    with pytest.raises(PermissionDenied):
        env["service"].statement(Y0, Y1)
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.income_statement.%%'")}
    assert codes == {"rep.income_statement.view", "rep.income_statement.export"}


# ---- الشاشة ----------------------------------------------------------------
def make_screen(env, opened=None):
    from app.ui.screens.income_statement_screen import IncomeStatementScreen

    opened = opened if opened is not None else []

    class FakeLedger:
        def show_account(self, *args, **kwargs):
            opened.append(("show", args, kwargs))

    def opener(key):
        opened.append((key,))
        return FakeLedger()

    return IncomeStatementScreen(env["service"], opener=opener, prefs=env["prefs"], today=D(2026, 12, 13))


def shown(screen):
    return [screen.COLUMNS[c][0] for c in range(screen.table.columnCount()) if not screen.table.isColumnHidden(c)]


def text(screen, r, key):
    item = screen.table.item(r, screen.column_keys().index(key))
    return item.text() if item is not None else ""


def test_screen(env, tmp_path, monkeypatch):
    from app.ui.screens import income_statement_screen as mod

    opened: list = []
    screen = make_screen(env, opened)
    try:
        # بيفتح على من أول السنة لحد آخر الشهر ده · الحسابات الرئيسية · كل الأعمدة
        f = screen.filters()
        assert (f["date_from"], f["date_to"]) == (Y0, Y1) and f["cost_center_id"] is None
        assert screen.period_buttons.checkedButton().text() == "من أول السنة"
        assert screen.level_buttons.checkedButton().text() == "الحسابات الرئيسية" and screen.level == 2
        assert shown(screen) == ["code", "name", "amount", "pct"] and screen.pct_check.isChecked()
        assert not screen.new_button.isVisible() and not screen.search.isVisibleTo(screen)
        rows = screen.table.rows
        r42 = next(i for i, r in enumerate(rows) if r["code"] == "42")
        assert text(screen, r42, "amount") == "(500.00)" and text(screen, r42, "pct") == "(4.3%)"
        net = next(i for i, r in enumerate(rows) if r["kind"] == "net")
        assert text(screen, net, "code") == "صافي الربح (قبل الضرايب)" and text(screen, net, "amount") == "3,855.00"
        assert screen.cards["np"][1].text() == "3,855.00" and screen.cards["np"][0].text() == "صافي الربح"
        assert screen.cards["ns"][1].text() == "11,500.00" and screen.cards["opex"][1].text() == "1,750.00"
        assert "هامش 47.8%" in screen.cards["gp"][2].text()
        assert "المحققة <b>50.00</b>" in screen.fx_label.text() and "الصافي 80.00" in screen.fx_label.text()
        assert screen.fx_label.isVisibleTo(screen)
        # ▸ يفتح الفرعي من غير ما يقرا من القاعدة تاني
        calls: list = []
        real_statement = screen.service.statement
        screen.service.statement = lambda **kw: calls.append(kw)
        r41 = next(i for i, r in enumerate(screen.table.rows) if r["code"] == "41")
        assert text(screen, r41, "name").startswith("▸")
        screen._on_click(r41, 1)
        assert [r["code"] for r in screen.table.rows if r["kind"] == "account"] == ["4101", "4102"]
        assert text(screen, r41, "name").startswith("▾") and not calls
        screen._on_click(r41, 1)
        assert not [r for r in screen.table.rows if r["kind"] == "account"]
        screen.set_level(3)
        assert len([r for r in screen.table.rows if r["kind"] == "account"]) == 11 and not calls
        screen.set_level(1)
        assert [r["kind"] for r in screen.table.rows][-1] == "net" and len(screen.table.rows) == 7
        screen.set_level(2)
        screen.service.statement = real_statement
        # الدبل كليك على حساب = دفتر الأستاذ بنفس الفترة والفلاتر
        r52 = next(i for i, r in enumerate(screen.table.rows) if r["code"] == "52")
        screen._on_double_click(r52, 1)
        assert opened[-2] == ("general_ledger",)
        acc_52 = one(env["db"], "SELECT id FROM acc.accounts WHERE code = '52'")
        assert opened[-1] == ("show", (acc_52, Y0, Y1), {"cost_center_id": None, "project_id": None})
        sec = next(i for i, r in enumerate(screen.table.rows) if r["kind"] == "section")
        screen._on_double_click(sec, 1)
        assert len(opened) == 2
        # ☑ % = عمود النسبة في ⚙ (وبيتحفظ للمستخدم)
        screen.pct_check.setChecked(False)
        assert shown(screen) == ["code", "name", "amount"]
        assert env["prefs"].get_safe("income_statement.columns") == ["code", "name", "amount"]
        screen.set_column_visible("code", False)
        net = next(i for i, r in enumerate(screen.table.rows) if r["kind"] == "net")
        assert text(screen, net, "name") == "صافي الربح (قبل الضرايب)"
        screen.reset_columns()
        assert shown(screen) == ["code", "name", "amount", "pct"] and screen.pct_check.isChecked()
        # فلتر أمر التوريد · فترة سريعة
        screen.project_edit.set_value(env["prj"])
        assert screen.result["project_id"] == env["prj"] and screen.cards["np"][1].text() == "3,250.00"
        assert "PRJ-I" in screen.title_label.text()
        r51 = next(i for i, r in enumerate(screen.table.rows) if r["code"] == "51")
        screen._on_double_click(r51, 1)
        assert opened[-1][2] == {"cost_center_id": None, "project_id": env["prj"]}
        screen.project_edit.set_value(0)
        screen.cc_edit.set_value(env["cc_a"])
        assert screen.cards["np"][0].text() == "صافي الخسارة" and screen.cards["np"][1].text() == "(1,500.00)"
        assert not screen.fx_label.isVisibleTo(screen)
        screen.cc_edit.set_value(0)
        chip = next(c for c in screen.period_buttons.buttons() if c.property("value") == "last_year")
        chip.click()
        assert (screen.result["date_from"], screen.result["date_to"]) == (D(2025, 1, 1), D(2025, 12, 31))
        assert screen.cards["np"][1].text() == "1,000.00"
        assert screen._chip_range("quarter") == (D(2026, 10, 1), Y1)
        assert screen._chip_range("last_month") == (D(2026, 11, 1), D(2026, 11, 30))
        assert screen._chip_range("month") == (D(2026, 12, 1), Y1)
        # الإكسل: الصفوف والأعمدة الظاهرة + فروق العملة
        next(c for c in screen.period_buttons.buttons() if c.property("value") == "ytd").click()
        path = tmp_path / "is.xlsx"
        monkeypatch.setattr(mod.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(path), ""))
        screen.export_excel()
        from openpyxl import load_workbook

        ws = load_workbook(path).active
        values = [[c.value for c in row] for row in ws.iter_rows()]
        assert values[0] == ["الكود", "البند", "المبلغ (بالجنيه)", "% من صافي المبيعات"]
        assert ["42", "مردودات المبيعات", "(500.00)", "(4.3%)"] in values
        assert ["41", "المبيعات", "12,000.00", "104.3%"] in values
        assert ["صافي الربح (قبل الضرايب)", None, "3,855.00", "33.5%"] in values
        assert ["💱 صافي فروق العملة", None, "80.00", None] in values
        assert env["shown"][-1] == "اتصدّرت قائمة الدخل."
    finally:
        screen.close()
        screen.deleteLater()


def test_ledger_show_account(env):
    from app.services.general_ledger_service import GeneralLedgerService
    from app.ui.screens.general_ledger_screen import GeneralLedgerScreen

    ledger = GeneralLedgerScreen(GeneralLedgerService(env["db"]), opener=lambda _k: None, prefs=env["prefs"])
    try:
        acc = one(env["db"], "SELECT id FROM acc.accounts WHERE code = '5201'")
        ledger.show_account(acc, Y0, Y1, cost_center_id=env["cc_a"])
        f = ledger.filters()
        assert f["account_ids"] == [acc] and (f["date_from"], f["date_to"]) == (Y0, Y1)
        assert f["cost_center_id"] == env["cc_a"] and f["project_id"] is None and not f["include_drafts"]
        assert ledger.result["debit"] == D_(1200)
    finally:
        ledger.close()
        ledger.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.income_statement.view"})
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

    target = reg.find_target("rep", "income_statement")
    assert target.kind == "report" and target.action_codes() == ("view", "export") and target.icon == "📊"
    assert "income_statement" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "income_statement")
    assert item is not None and item["module"] == "rep" and item["title"] == "قائمة الدخل"
    groups = reg.section("rep").groups
    titles = [g.title for g in groups]
    index = titles.index("القوائم المالية")
    assert titles[index-1:index+3] == ["الخزينة والسندات", "القوائم المالية", "تقارير المخزون", "تقارير الأصول"]
    assert groups[index].icon == "📑" and groups[index].targets[0].code == "income_statement"
