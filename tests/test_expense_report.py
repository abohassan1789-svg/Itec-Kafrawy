"""اختبارات «💳 تقرير المصروفات» (المرحلة 12 — زي «💸 تقرير سندات الصرف»: سطر لكل مصروف).

البيانات (وهمية — 2026): نوع رئيسي «مصاريف السيارات» تحته «بنزين» و«صيانة سيارات فرعي» ← كهرباء 1,000 + ض.ق.م 14% من
الخزنة (مستلم · إيصال R-3301 · PRJ-T) · إيجار 5,000 من البنك · بنزين 300 من الخزنة · صيانة 100$ بسعر 49 من خزنة
الدولار (موزّعة على PRJ-T و PRJ-2) · مسودة · ومصروف 2025 برة الفترة.
"""

from __future__ import annotations

import datetime as dt
import gc
from decimal import Decimal

import pytest
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError, PermissionDenied
from app.services.expense_report_service import ExpenseReportService
from app.services.expense_service import ExpenseService
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.user_prefs_service import UserPrefsService
from app.ui.common import messages
from tests.helpers import check_paged_report

Y0, Y1 = dt.date(2026, 1, 1), dt.date(2026, 12, 31)
D_ = Decimal
D = dt.date


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def env(qapp, temp_db, monkeypatch):
    migrator.migrate(temp_db)
    db = temp_db
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
               "('2025', '2025-01-01', '2025-12-31'), ('2026', '2026-01-01', '2026-12-31')")
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    shown: list[str] = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    db.execute("UPDATE core.currencies SET is_active = true WHERE code = 'USD'")
    db.execute("INSERT INTO core.exchange_rates (currency_id, rate_date, rate) "
               "SELECT id, '2025-01-01', 48 FROM core.currencies WHERE code = 'USD'")
    db.execute("UPDATE cash.treasuries SET currency_code = 'USD' WHERE code = 'TRS-002'")   # خزنة بالدولار
    center = one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    prj, prj2 = (one(db, "INSERT INTO acc.projects (code, name, cost_center_id, currency_code) "
                         "VALUES (%s, %s, %s, 'EGP') RETURNING id", code, name, center)
                 for code, name in (("PRJ-T", "توريدات مشروع البرج"), ("PRJ-2", "لوحات مصنع العاشر")))
    car_acc = one(db, "SELECT account_id FROM exp.expense_types WHERE code = 'EXT-009'")
    cars = one(db, "INSERT INTO exp.expense_types (seq, name_ar, account_id) VALUES (11, 'مصاريف السيارات', %s) "
                   "RETURNING id", car_acc)
    fuel = one(db, "INSERT INTO exp.expense_types (seq, name_ar, account_id, parent_id) "
                   "VALUES (12, 'بنزين', %s, %s) RETURNING id", car_acc, cars)
    repair = one(db, "INSERT INTO exp.expense_types (seq, name_ar, account_id, parent_id) "
                     "VALUES (13, 'صيانة سيارات فرعي', %s, %s) RETURNING id", car_acc, cars)
    power = one(db, "SELECT id FROM exp.expense_types WHERE code = 'EXT-001'")
    rent = one(db, "SELECT id FROM exp.expense_types WHERE code = 'EXT-002'")
    box = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")
    usd_box = one(db, "SELECT id FROM cash.treasuries WHERE code = 'TRS-002'")
    bank = one(db, "SELECT id FROM cash.bank_accounts WHERE code = 'BNK-001-01'")
    svc = ExpenseService(db)

    def spend(day, etype, amount, post=True, **kw):
        data = {"expense_date": day, "expense_type_id": etype, "source_kind": "treasury", "treasury_id": box,
                "bank_account_id": None, "amount": amount, "description": "مصروف", "alloc_mode": "none"} | kw
        return svc.save_draft(None, data, post=post)

    e = {"OLD": spend(D(2025, 12, 20), power, "50"),
         "P": spend(D(2026, 2, 5), power, "1000", has_vat=True, payee="شركة توزيع الكهرباء", receipt_no="R-3301",
                    alloc_mode="single", project_id=prj, description="فاتورة كهرباء المقر"),
         "R": spend(D(2026, 2, 10), rent, "5000", source_kind="bank", treasury_id=None, bank_account_id=bank,
                    description="إيجار مخزن فبراير"),
         "F": spend(D(2026, 2, 12), fuel, "300", description="بنزين عربية التوزيع"),
         "U": spend(D(2026, 2, 15), repair, "100", treasury_id=usd_box, fx_rate="49", alloc_mode="multi",
                    split_method="manual", allocations=[{"project_id": prj, "amount": "60"},
                                                        {"project_id": prj2, "amount": "40"}],
                    description="قطع غيار — MCC"),
         "DRAFT": spend(D(2026, 2, 20), rent, "77", post=False)}
    no = {k: one(db, "SELECT coalesce(expense_no, 'مسودة ' || draft_no) FROM exp.expenses WHERE id = %s", x)
          for k, x in e.items()}
    bank_name = one(db, "SELECT a.name_ar FROM cash.bank_accounts b JOIN acc.accounts a ON a.id = b.account_id "
                        "WHERE b.id = %s", bank)
    yield {"db": db, "shown": shown, "service": ExpenseReportService(db), "prefs": UserPrefsService(db),
           "cars": cars, "fuel": fuel, "repair": repair, "power": power, "rent": rent, "prj": prj, "prj2": prj2,
           "box": box, "usd_box": usd_box, "bank": bank, "bank_name": bank_name, "e": e, "no": no}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def lines_of(res):
    return [r for r in res["rows"] if r["kind"] == "line"]


def docs_of(res):
    return [r["doc_no"] for r in lines_of(res)]


# ---- التقرير -------------------------------------------------------------------
def test_report_lines_and_totals(env):
    res = env["service"].report(Y0, Y1)
    no = env["no"]
    assert res["is_all"] and res["expense_type"] is None
    assert docs_of(res) == [no["P"], no["R"], no["F"], no["U"]]                 # بالتاريخ · من غير 2025 والمسودة
    assert (res["treasury"]["docs"], res["treasury"]["amount"]) == (3, D_("6340"))   # 1,140 + 300 + 4,900
    assert (res["bank"]["docs"], res["bank"]["amount"]) == (1, D_("5000"))
    assert (res["docs"], res["amount"], res["net"], res["vat"]) == (4, D_("11340"), D_("11200"), D_("140"))
    ls = lines_of(res)
    p = ls[0]
    assert p["expense_type"] == "كهرباء" and p["source"].startswith("💵") and p["amount"] == 1140
    assert (p["net"], p["vat"], p["payee"], p["receipt_no"]) == (1000, 140, "شركة توزيع الكهرباء", "R-3301")
    assert (p["project"], p["description"], p["currency"], p["amount_fc"], p["fc"]) == (
        "PRJ-T", "فاتورة كهرباء المقر", "EGP", None, "")
    r = ls[1]
    assert r["source_kind"] == "bank" and r["source"] == f"🏦 {env['bank_name']}"
    assert (r["amount"], r["vat"], r["project"]) == (5000, 0, "")
    u = ls[3]                                                     # دولار بسعر 49 · موزّع على أمرين
    assert (u["amount"], u["amount_fc"], u["fx_rate"], u["currency"]) == (4900, 100, "49", "USD")
    assert u["project"] == "PRJ-T · PRJ-2" and u["fc"] == "100.00 USD × 49" and u["expense_type"] == "صيانة سيارات فرعي"
    tails = [r for r in res["rows"] if r["kind"] != "line"]
    assert [r["kind"] for r in tails] == ["total_treasury", "total_bank", "grand"]
    assert tails[0]["amount"] == 6340 and tails[1]["amount"] == 5000 and tails[2]["amount"] == 11340
    assert "3 مصروف" in tails[0]["label"] and "إجمالي المصروفات" in tails[2]["label"] and tails[2]["vat"] == 140


def test_filters(env):
    s, no = env["service"], env["no"]
    # النوع: الرئيسي بيجيب اللي تحته · الفرعي لوحده
    res = s.report(Y0, Y1, expense_type_id=env["cars"])
    assert not res["is_all"] and res["expense_type"]["name"] == "مصاريف السيارات" and res["expense_type"]["has_children"]
    assert docs_of(res) == [no["F"], no["U"]]
    assert docs_of(s.report(Y0, Y1, expense_type_id=env["fuel"])) == [no["F"]]
    assert docs_of(s.report(Y0, Y1, expense_type_id=env["power"])) == [no["P"]]
    # صرف من · الخزنة / البنك · العملة
    res = s.report(Y0, Y1, source_kind="bank")
    assert docs_of(res) == [no["R"]] and [r["kind"] for r in res["rows"]] == ["line", "grand"]
    assert docs_of(s.report(Y0, Y1, source_kind="treasury")) == [no["P"], no["F"], no["U"]]
    assert docs_of(s.report(Y0, Y1, treasury_id=env["usd_box"])) == [no["U"]]
    assert docs_of(s.report(Y0, Y1, bank_account_id=env["bank"])) == [no["R"]]
    assert docs_of(s.report(Y0, Y1, currency_code="USD")) == [no["U"]]
    # أمر التوريد (أمر واحد أو موزّع) · عليها ض.ق.م · المسودات
    assert docs_of(s.report(Y0, Y1, project_id=env["prj"])) == [no["P"], no["U"]]
    assert docs_of(s.report(Y0, Y1, project_id=env["prj2"])) == [no["U"]]
    assert docs_of(s.report(Y0, Y1, with_vat=True)) == [no["P"]]
    res = s.report(Y0, Y1, include_drafts=True)
    assert no["DRAFT"] in docs_of(res) and next(r for r in lines_of(res) if r["is_draft"])["amount"] == 77
    # البحث: رقم المصروف / النوع / البيان / المستلم / رقم الإيصال / أمر التوريد
    assert docs_of(s.report(Y0, Y1, search="R-3301")) == [no["P"]]
    assert docs_of(s.report(Y0, Y1, search="توزيع الكهرباء")) == [no["P"]]
    assert docs_of(s.report(Y0, Y1, search="بنزين")) == [no["F"]]
    assert docs_of(s.report(Y0, Y1, search="MCC")) == [no["U"]]
    assert docs_of(s.report(Y0, Y1, search="PRJ-2")) == [no["U"]]
    assert docs_of(s.report(Y0, Y1, search=no["R"])) == [no["R"]]
    assert s.report(Y0, Y1, search="مفيش حاجة كده")["rows"] == []
    # الفترة: 2025 بس
    assert docs_of(s.report(D(2025, 1, 1), D(2025, 12, 31))) == [no["OLD"]]
    with pytest.raises(BusinessError):
        s.report(Y0, Y1, source_kind="cheque")


def test_paging(env):
    s = env["service"]
    first = s.report(Y0, Y1, page=1, page_size=3)
    assert first["pages"] == 2 and len(first["rows"]) == 3 and all(r["kind"] == "line" for r in first["rows"])
    last = s.report(Y0, Y1, page=2, page_size=3)
    assert [r["kind"] for r in last["rows"]] == ["line", "total_treasury", "total_bank", "grand"]
    assert last["amount"] == first["amount"] == D_("11340")
    assert s.report(Y0, Y1, page=9, page_size=3, expense_type_id=env["rent"])["page"] == 1
    assert len(lines_of(s.report(Y0, Y1, page_size=None))) == 4


def test_pages_are_the_full_report_cut_in_pages(env):
    """المرحلة 11 من إصلاح الأداء: مصروفات الصفحة بتتحدّد الأول وتفاصيلها هي بس — والنتيجة هي هي."""
    s = env["service"]
    period = {"date_from": D(2025, 1, 1), "date_to": Y1}
    cases = [period, {**period, "include_drafts": True}, {**period, "with_vat": True},
             {**period, "source_kind": "treasury"}, {**period, "expense_type_id": env["cars"]},
             {**period, "project_id": env["prj"]}, {**period, "search": "PRJ-T"},
             {**period, "search": "مصروف", "include_drafts": True}]
    check_paged_report(env["db"], s.report, cases, ("docs", "amount", "net", "vat", "treasury", "bank"), "string_agg")


def test_default_period_and_choices(env):
    service = env["service"]
    assert service.default_period(D(2026, 12, 13)) == (D(2026, 11, 1), D(2026, 12, 31))
    assert service.report()["date_from"] == service.default_period()[0]
    kinds = {s["kind"] for s in service.sources()}
    assert kinds == {"treasury", "bank"} and set(service.currencies()) == {"EGP", "USD"}
    types = {t["name"]: t for t in service.expense_types()}
    assert types["مصاريف السيارات"]["has_children"] and not types["بنزين"]["has_children"]


def test_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False}, set())
    with pytest.raises(PermissionDenied):
        env["service"].report(Y0, Y1)
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.expenses_report.%%'")}
    assert codes == {"rep.expenses_report.view", "rep.expenses_report.export"}


# ---- الشاشة ----------------------------------------------------------------
def make_screen(env, opened=None):
    from app.ui.screens.expense_report_screen import ExpenseReportScreen

    opened = opened if opened is not None else []

    class FakeWindow:
        class table:  # noqa: N801
            @staticmethod
            def select_id(_i):
                return True

            @staticmethod
            def clearSelection():  # noqa: N802
                pass

        def load(self, doc_id):
            opened.append(("load", doc_id))
            return True

    def opener(key):
        opened.append((key, None))
        return FakeWindow()

    return ExpenseReportScreen(env["service"], opener=opener, prefs=env["prefs"])


def set_year(screen):
    screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 1, 1))
    screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 12, 31))


def shown(screen):
    return [screen.COLUMNS[c][0] for c in range(screen.table.columnCount()) if not screen.table.isColumnHidden(c)]


def line_docs(screen):
    return [r["doc_no"] for r in screen.table.rows if r["kind"] == "line"]


def test_screen(env, monkeypatch, tmp_path):
    from app.ui.screens import expense_report_screen as mod

    no = env["no"]
    opened: list = []
    screen = make_screen(env, opened)
    try:
        # بيفتح على كل الأنواع وآخر شهرين · الأعمدة الافتراضية
        f = screen.filters()
        assert f["expense_type_id"] is None and (f["date_from"], f["date_to"]) == env["service"].default_period()
        assert screen.period_buttons.checkedButton().text() == "آخر شهرين" and screen.result["is_all"]
        assert shown(screen) == list(mod.DEFAULT_COLUMNS) and "vat" not in shown(screen)
        assert not screen.new_button.isVisible() and not screen.search.isVisibleTo(screen)
        set_year(screen)
        t, rows = screen.table, screen.table.rows
        assert [r["kind"] for r in rows] == ["line"] * 4 + ["total_treasury", "total_bank", "grand"]
        assert screen.cards["docs"][0].text() == "4" and screen.cards["treasury"][0].text() == "6,340.00"
        assert screen.cards["bank"][0].text() == "5,000.00" and screen.cards["vat"][0].text() == "140.00"
        assert screen.cards["total"][0].text() == "11,340.00" and "قبل الضريبة 11,200.00" in screen.cards["total"][1].text()
        assert "3 من خزائن · 1 من بنوك" in screen.cards["docs"][1].text()
        col = {k: c for c, (k, _t) in enumerate(screen.COLUMNS)}
        assert t.item(0, col["doc_no"]).text() == no["P"] and t.item(0, col["amount"]).text() == "1,140.00"
        assert t.item(3, col["amount"]).text() == "4,900.00" and t.item(3, col["amount"]).toolTip() == "100.00 USD × 49"
        grand = len(rows) - 1
        assert "إجمالي المصروفات" in t.item(grand, 0).text() and t.columnSpan(grand, 0) == screen.MONEY_START
        assert t.item(grand, col["amount"]).text() == "11,340.00"
        assert "4 مصروف" in screen.count_label.text()
        # النوع: الرئيسي (عمود النوع بيفضل) · الفرعي (عمود النوع بيستخبى)
        screen.type_edit.set_value(env["cars"])
        assert "expense_type" in shown(screen) and "وكل اللي تحته" in screen.title_label.text()
        assert line_docs(screen) == [no["F"], no["U"]]
        screen.type_edit.set_value(env["fuel"])
        assert "expense_type" not in shown(screen) and "بنزين" in screen.title_label.text()
        assert line_docs(screen) == [no["F"]]
        screen.type_edit.set_value(mod.ALL_ID)
        # صرف من ← قايمة الخزائن / البنوك · العملة · عليها ض.ق.م · المسودات · البحث
        screen.kind_combo.setCurrentIndex(screen.kind_combo.findData("bank"))
        assert all(str(screen.source_combo.itemData(i)).startswith("bank:")
                   for i in range(1, screen.source_combo.count()))
        assert line_docs(screen) == [no["R"]]
        screen.kind_combo.setCurrentIndex(0)
        screen.source_combo.setCurrentIndex(screen.source_combo.findData(f"treasury:{env['usd_box']}"))
        assert line_docs(screen) == [no["U"]]
        screen.source_combo.setCurrentIndex(0)
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("USD"))
        assert line_docs(screen) == [no["U"]]
        screen.currency_combo.setCurrentIndex(0)
        screen.project_edit.set_value(env["prj2"])
        assert line_docs(screen) == [no["U"]]
        screen.project_edit.set_value(mod.ALL_ID)
        screen.vat_check.setChecked(True)
        assert line_docs(screen) == [no["P"]] and "عليها ض.ق.م" in screen.title_label.text()
        screen.vat_check.setChecked(False)
        screen.drafts_check.setChecked(True)
        assert any(r.get("is_draft") for r in screen.table.rows) and "شامل المسودات" in screen.summary_label.text()
        screen.drafts_check.setChecked(False)
        screen.find_edit.setText("R-3301")
        screen.run()
        assert line_docs(screen) == [no["P"]]
        screen.find_edit.clear()
        # دبل كليك ← المصروف في شاشته
        screen._on_double_click(1, 0)
        assert opened == [("expenses", None), ("load", env["e"]["R"])]
        # ⚙ الأعمدة: قبل الضريبة · ض.ق.م · أمر التوريد · إخفاء التاريخ ← الكلام بيتنقل · بيتحفظ · الإكسل بالظاهر بس
        assert "نوع فرعي" in screen.column_actions["expense_type"].text()
        assert not screen.column_actions["doc_no"].isEnabled()
        for key in ("net", "vat", "project"):
            screen.column_actions[key].setChecked(True)
        screen.column_actions["doc_date"].setChecked(False)
        assert {"net", "vat", "project"} <= set(shown(screen)) and "doc_date" not in shown(screen)
        assert screen._anchor == "doc_no"
        grand = len(screen.table.rows) - 1
        assert "إجمالي المصروفات" in t.item(grand, col["doc_no"]).text()
        assert t.columnSpan(grand, col["doc_no"]) == screen.MONEY_START - col["doc_no"]
        assert t.item(grand, col["vat"]).text() == "140.00" and t.item(grand, col["net"]).text() == "11,200.00"
        assert t.item(3, col["project"]).text() == "PRJ-T · PRJ-2"
        saved = env["prefs"].get("expenses_report.columns")
        assert "vat" in saved and "doc_date" not in saved
        again = make_screen(env)
        try:
            assert again.visible_keys == saved
        finally:
            again.close()
            again.deleteLater()
        target = tmp_path / "exp.xlsx"
        monkeypatch.setattr("app.ui.screens.expense_report_screen.QFileDialog.getSaveFileName",
                            lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        assert target.exists() and "اتصدّر" in env["shown"][-1]
        from openpyxl import load_workbook

        ws = load_workbook(target).active
        assert [c.value for c in ws[1]] == [dict(screen.COLUMNS)[k] for k in shown(screen)]
        assert ws.cell(ws.max_row, 1).value.startswith("إجمالي المصروفات")
        screen.reset_columns()
        assert shown(screen) == list(mod.DEFAULT_COLUMNS)
    finally:
        screen.close()
        screen.deleteLater()


def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.expenses_report.view"})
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

    target = reg.find_target("rep", "expenses_report")
    assert target.kind == "report" and target.action_codes() == ("view", "export") and target.icon == "💳"
    assert "expenses_report" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "expenses_report")
    assert item is not None and item["module"] == "rep" and item["title"] == "تقرير المصروفات"
    group = next(g for g in reg.section("rep").groups if any(t.code == "expenses_report" for t in g.targets))
    assert group.title == "الخزينة والسندات" and group.icon == "🏦"
    codes = [t.code for t in group.targets]
    assert codes[-3:] == ["payment_vouchers_report", "receipt_vouchers_report", "expenses_report"]
