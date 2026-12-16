"""اختبارات تقرير «🏦 كشف حساب بنك» (المرحلة 12 — نفس تصميم كشف الخزينة): الرصيد السابق · الرصيد الجاري ·
كل الحسابات والتحويل بين حسابين بنكيين · فلتر البنك والعملة · حساب بالدولار (الأرقام بالجنيه والعملة للعلم) ·
المسودات · الطرف · نوع المستند والبحث · الصفحات · الصلاحيات · جهاز تاني بيرحّل في نفس الوقت · الشاشة والقايمة.

البيانات (كلها وهمية):
* BNK-001-01 (البنك الأهلي — جاري، 110201) · BNK-002-01 (بنك مصر — جاري، 110202) — من الـ migration.
* BNK-001-02 (البنك الأهلي — دولار، 110203 USD) — بيتضاف هنا.
"""

from __future__ import annotations

import datetime as dt
import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.database.db import Database
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.bank_statement_service import BankStatementService
from app.services.errors import BusinessError, PermissionDenied
from app.services.permissions_sync_service import PermissionsSyncService
from app.ui.common import messages

Y0, Y1 = dt.date(2026, 1, 1), dt.date(2026, 12, 31)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def env(qapp, temp_db, monkeypatch):
    migrator.migrate(temp_db)
    temp_db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                    "('2025', '2025-01-01', '2025-12-31'), ('2026', '2026-01-01', '2026-12-31')")
    AuthService(temp_db).seed_admin()
    PermissionsSyncService(temp_db).sync()
    SESSION.clear()
    assert AuthService(temp_db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    shown: list[str] = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "warn", lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "info", lambda _p, _t, text: shown.append(text))
    db = temp_db
    # حساب بالدولار في البنك الأهلي (BNK-001-02)
    parent = one(db, "SELECT id FROM acc.accounts WHERE code = '1102'")
    usd = one(db, "INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, classification, "
                  "cash_flow, role_code, currency_code) VALUES ('110203', 'البنك الأهلي — جاري USD', %s, true, "
                  "'asset', 'dr', 'current', 'cash', 'bank', 'USD') RETURNING id", parent)
    db.execute("INSERT INTO cash.bank_accounts (bank_id, seq, code, account_type, currency_code, account_id) "
               "VALUES ((SELECT id FROM cash.banks WHERE seq = 1), 2, '', 'current', 'USD', %s)", [usd])
    cus = one(db, "SELECT id FROM party.customers WHERE code = '0'")
    sup = one(db, "SELECT id FROM party.suppliers ORDER BY seq LIMIT 1")
    e = {
        "OLD": entry(db, "2025-12-20", "رصيد قديم", [("110201", 1000, 0), ("4101", 0, 1000)]),
        "R1": entry(db, "2026-01-10", "إيداع من العميل", [("110201", 500, 0), ("1103", 0, 500, cus)]),
        "P1": entry(db, "2026-02-05", "سداد للمورد بتحويل", [("2101", 200, 0, sup), ("110201", 0, 200)]),
        "T1": entry(db, "2026-03-01", "تحويل لبنك مصر", [("110202", 300, 0), ("110201", 0, 300)]),
        "X1": entry(db, "2026-03-10", "مصاريف بنكية", [("5202", 50, 0), ("110202", 0, 50)]),
        "C1": entry(db, "2026-04-01", "إيداع نقدية من الخزنة", [("110201", 100, 0), ("110101", 0, 100)]),
        "D1": entry(db, "2026-04-15", "مسودة إيداع", [("110201", 7777, 0), ("4101", 0, 7777)], post=False),
        "U1": entry(db, "2026-04-20", "شراء دولار", [("110203", 100, 0, None, ("USD", 50, 2)), ("110201", 0, 100)]),
        "N1": entry(db, "2027-01-05", "السنة الجاية", [("110201", 9, 0), ("4101", 0, 9)], post=False),
    }
    yield {"db": db, "shown": shown, "service": BankStatementService(db), "cus": cus, "sup": sup, "e": e}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def entry(db, d, desc, lines, post=True):
    """قيد يدوي بالـ SQL (ولو post ← يترحّل وياخد رقم JV) — السطر: (حساب، مدين، دائن، [طرف]، [(عملة، سعر، مبلغ)])."""
    year = one(db, "SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date", d)
    if year is None:
        return None
    eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, %s, %s) "
                  "RETURNING id", d, year, desc)
    for n, line in enumerate(lines, start=1):
        code, dr, cr, *rest = line
        party = rest[0] if rest else None
        cur, rate, fc = rest[1] if len(rest) > 1 else (None, None, None)
        a = db.fetch_one("SELECT id, party_kind FROM acc.accounts WHERE code = %s", [code])
        col = {"customer": "customer_id", "supplier": "supplier_id"}.get(a["party_kind"], "customer_id")
        db.execute(f"INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, {col}, "
                   "currency_code, fx_rate, amount_fc) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                   [eid, n, a["id"], dr, cr, party, cur, rate, fc])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def lines_of(res):
    return [r for r in res["rows"] if r["kind"] == "line"]


def bid(db, code):
    return one(db, "SELECT id FROM cash.bank_accounts WHERE code = %s", code)


def bank(db, seq):
    return one(db, "SELECT id FROM cash.banks WHERE seq = %s", seq)


# ---- الكشف -------------------------------------------------------------------
def test_single_account_prev_running_party(env):
    db, service = env["db"], env["service"]
    res = service.statement(bid(db, "BNK-001-01"), Y0, Y1)
    assert res["prev"] == 1000 and res["debit"] == 600 and res["credit"] == 600 and res["end"] == 1000
    assert res["in_count"] == 2 and res["out_count"] == 3 and res["lines"] == 5
    assert [r["kind"] for r in res["rows"]] == ["prev"] + ["line"] * 5 + ["total", "end"]
    ls = lines_of(res)
    assert [(r["debit"], r["credit"], r["balance"]) for r in ls] == [
        (500, 0, 1500), (0, 200, 1300), (0, 300, 1000), (100, 0, 1100), (0, 100, 1000)]
    assert ls[0]["party_kind"] == "customer" and ls[0]["party_kind_name"] == "عميل"
    assert ls[1]["party_kind"] == "supplier" and ls[2]["party"] == ""
    assert ls[0]["doc_no"] == "JV-2026-00001" and not ls[0]["is_draft"]
    assert ls[0]["bank_account_code"] == "BNK-001-01" and ls[0]["entry_id"] == env["e"]["R1"]
    assert res["bank_accounts"][0]["code"] == "BNK-001-01" and res["bank_account_id"] == bid(db, "BNK-001-01")
    # من فبراير ← الرصيد السابق = 1500
    res = service.statement(bid(db, "BNK-001-01"), dt.date(2026, 2, 1), Y1)
    assert res["prev"] == 1500 and res["end"] == 1000 and len(lines_of(res)) == 4
    # «إلى» قبل «من» بيتقلب · حساب مش موجود ← رسالة
    assert service.statement(bid(db, "BNK-001-01"), Y1, Y0)["date_from"] == Y0
    with pytest.raises(BusinessError, match="مش موجود"):
        service.statement(99999, Y0, Y1)


def test_all_accounts_hide_transfers(env):
    db, service = env["db"], env["service"]
    res = service.statement(None, Y0, Y1)
    # التحويل لبنك مصر (300) وشراء الدولار (100) مابيظهروش · المصاريف البنكية 50 بتظهر
    assert res["is_all"] and [h["code"] for h in res["bank_accounts"]] == ["BNK-001-01", "BNK-001-02", "BNK-002-01"]
    assert res["prev"] == 1000 and res["debit"] == 600 and res["credit"] == 250 and res["end"] == 1350
    assert [r["bank_account_code"] for r in lines_of(res)] == ["BNK-001-01", "BNK-001-01", "BNK-002-01",
                                                              "BNK-001-01"]
    one_by_one = sum(service.statement(bid(db, c), Y0, Y1)["end"] for c in ("BNK-001-01", "BNK-001-02",
                                                                           "BNK-002-01"))
    assert one_by_one == res["end"]


def test_bank_and_currency_filters(env):
    db, service = env["db"], env["service"]
    assert service.currencies() == ["EGP", "USD"]
    assert [(b["code"], b["name"]) for b in service.banks()] == [("BNK-001", "البنك الأهلي المصري"),
                                                                 ("BNK-002", "بنك مصر")]
    # البنك الأهلي (جاري + دولار): شراء الدولار مابيظهرش · التحويل لبنك مصر بيظهر
    nbe = service.statement(None, Y0, Y1, bank_id=bank(db, 1))
    assert nbe["bank_id"] == bank(db, 1) and len(nbe["bank_accounts"]) == 2
    assert nbe["debit"] == 600 and nbe["credit"] == 500 and nbe["end"] == 1100
    assert service.statement(None, Y0, Y1, bank_id=bank(db, 2))["end"] == 250
    # العملة: الدولار بس ← الأرقام بالجنيه والعملة للعلم في البيان
    usd = service.statement(None, Y0, Y1, currency="USD")
    ls = lines_of(usd)
    assert usd["end"] == 100 and len(ls) == 1 and ls[0]["debit"] == 100
    assert "2.00 USD × 50" in ls[0]["description"]
    egp = service.statement(None, Y0, Y1, currency="EGP")
    assert egp["end"] == 1250 and any(r["credit"] == 100 for r in lines_of(egp))      # شراء الدولار خارج
    with pytest.raises(BusinessError, match="مفيش حسابات بنكية بعملة USD"):
        service.statement(None, Y0, Y1, currency="USD", bank_id=bank(db, 2))
    # حساب واحد ← فلتر البنك والعملة مالهمش لازمة
    one_acc = service.statement(bid(db, "BNK-002-01"), Y0, Y1, currency="USD", bank_id=bank(db, 1))
    assert one_acc["end"] == 250 and one_acc["bank_id"] is None and one_acc["currency"] is None


def test_drafts_checkbox(env):
    db, service = env["db"], env["service"]
    a1 = bid(db, "BNK-001-01")
    assert all(r["debit"] != 7777 for r in lines_of(service.statement(a1, Y0, Y1)))
    res = service.statement(a1, Y0, Y1, include_drafts=True)
    draft = [r for r in lines_of(res) if r["is_draft"]]
    assert len(draft) == 1 and draft[0]["debit"] == 7777 and draft[0]["doc_no"].startswith("مسودة")
    assert draft[0]["doc_type_name"].startswith("مسودة")
    assert res["end"] == 1000 + 7777


def test_type_summary_and_view_filters(env):
    db, service = env["db"], env["service"]
    a1 = bid(db, "BNK-001-01")
    res = service.statement(a1, Y0, Y1)
    assert len(res["by_type"]) == 1 and res["by_type"][0]["source_type"] == "manual"
    assert res["by_type"][0]["lines"] == 5 and res["by_type"][0]["debit"] == 600
    # البحث فلتر عرض: الرصيد الجاري والإجماليات زي ما هم
    found = service.statement(a1, Y0, Y1, search="سداد")
    ls = lines_of(found)
    assert len(ls) == 1 and ls[0]["credit"] == 200 and ls[0]["balance"] == 1300
    assert found["end"] == 1000 and found["filtered"] and "من غير الفلتر" in found["rows"][-2]["label"]
    assert len(lines_of(service.statement(a1, Y0, Y1, search="عميل نقدي"))) == 1    # بالطرف
    assert lines_of(service.statement(a1, Y0, Y1, source_type="sales_invoice")) == []
    assert len(lines_of(service.statement(a1, Y0, Y1, source_type="manual"))) == 5


def test_paging(env):
    db, service = env["db"], env["service"]
    a1 = bid(db, "BNK-001-01")
    p1 = service.statement(a1, Y0, Y1, page=1, page_size=3)
    assert p1["pages"] == 2 and [r["kind"] for r in p1["rows"]] == ["prev", "line", "line", "line"]
    p2 = service.statement(a1, Y0, Y1, page=2, page_size=3)
    assert [r["kind"] for r in p2["rows"]] == ["carry", "line", "line", "total", "end"]
    assert p2["rows"][0]["balance"] == 1000 and p2["rows"][1]["balance"] == 1100
    assert service.statement(a1, Y0, Y1, page=1, page_size=None)["pages"] == 1


def test_permissions(env):
    db, service = env["db"], env["service"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.treasury_statement.view", "cash.banks.view"})   # صلاحية الخزينة والبنوك مش كفاية
    with pytest.raises(PermissionDenied):
        service.statement(None, Y0, Y1)
    with pytest.raises(PermissionDenied):
        service.bank_accounts()
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.bank_statement.view"})
    assert service.statement(None, Y0, Y1)["end"] == 1350
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.bank_statement.%%'")}
    assert codes == {"rep.bank_statement.view", "rep.bank_statement.export"}


def test_other_device_posts_meanwhile(env, monkeypatch):
    """جهاز تاني بيرحّل وإحنا بنقرا: الكشف متطابق مع نفسه (لقطة واحدة) ومابيقفلش على التاني."""
    db = env["db"]
    other = Database(db.settings)
    try:
        service = BankStatementService(db)
        real = service.repository.previous_balance
        posted: list[int] = []

        def prev_then_post(*args, **kwargs):
            value = real(*args, **kwargs)
            if not posted:
                posted.append(entry(other, "2026-05-01", "من جهاز تاني", [("110201", 250, 0), ("4101", 0, 250)]))
            return value

        monkeypatch.setattr(service.repository, "previous_balance", prev_then_post)
        res = service.statement(bid(db, "BNK-001-01"), Y0, Y1)
        assert posted and res["end"] == 1000 and len(lines_of(res)) == 5
        monkeypatch.setattr(service.repository, "previous_balance", real)
        assert service.statement(bid(db, "BNK-001-01"), Y0, Y1)["end"] == 1250
    finally:
        other.close()


def test_default_period(env):
    service = env["service"]
    assert service.default_period(dt.date(2026, 5, 3)) == (Y0, Y1)
    assert service.default_period(dt.date(2031, 7, 9)) == (dt.date(2031, 1, 1), dt.date(2031, 12, 31))


# ---- الشاشة ----------------------------------------------------------------
def make_screen(env, opened=None):
    from app.ui.screens.bank_statement_screen import BankStatementScreen

    opened = opened if opened is not None else []

    class FakeWindow:
        def load(self, entry_id):
            opened.append(("load", entry_id))
            return False

    def opener(key):
        opened.append((key, None))
        return FakeWindow()

    return BankStatementScreen(env["service"], opener=opener)


def test_screen(env, monkeypatch, tmp_path):
    db, e = env["db"], env["e"]
    opened: list = []
    screen = make_screen(env, opened)
    try:
        # الافتراضي: كل الحسابات البنكية · كل البنوك · السنة المالية كلها · المرحّل بس
        f = screen.filters()
        assert f["bank_account_id"] is None and f["bank_id"] is None and f["date_from"] == Y0 and f["date_to"] == Y1
        assert not f["include_drafts"] and screen.period_buttons.checkedButton().text() == "السنة كلها"
        assert not screen.new_button.isVisible() and not screen.search.isVisibleTo(screen)
        assert screen.export_button.isVisibleTo(screen) and screen.export_button.isEnabled()
        headers = [screen.table.horizontalHeaderItem(c).text() for c in range(screen.table.columnCount())]
        assert headers == ["التاريخ", "الحساب", "نوع المستند", "رقم المستند", "البيان", "الطرف", "إيداعات",
                           "سحوبات", "الرصيد"]
        assert not screen.table.isColumnHidden(1)                      # كل الحسابات ← عمود «الحساب»
        assert screen.cards["end"][0].text() == "1,350.00" and screen.cards["prev"][0].text() == "1,000.00"
        assert screen.cards["credit"][1].text() == "2 حركة"
        assert "🏦 كل الحسابات البنكية" in screen.title_label.text() and "3 حساب" in screen.title_label.text()
        assert "حسابين بنكيين" in screen.summary_label.text()
        assert screen.type_table.rowCount() == 1 and screen.type_combo.count() == 2
        assert [screen.group_combo.itemText(i) for i in range(screen.group_combo.count())] == [
            "كل البنوك", "البنك الأهلي المصري", "بنك مصر"]
        # فلتر البنك ← القايمة بتتفلتر والكشف بيتعاد
        screen.group_combo.setCurrentIndex(1)
        assert screen.filters()["bank_id"] == bank(db, 1) and screen.cards["end"][0].text() == "1,100.00"
        assert "البنك الأهلي المصري" in screen.title_label.text()
        assert {r[0] for r in screen.account_edit._rows} == {
            0, bid(db, "BNK-001-01"), bid(db, "BNK-001-02")}
        screen.group_combo.setCurrentIndex(0)
        # العملة
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("USD"))
        assert screen.cards["end"][0].text() == "100.00"
        screen.currency_combo.setCurrentIndex(0)
        # حساب واحد
        screen.account_edit.set_value(bid(db, "BNK-001-01"))
        assert screen.filters()["bank_id"] is None and screen.table.isColumnHidden(1)
        rows = screen.table.rows
        assert [r["kind"] for r in rows] == ["prev"] + ["line"] * 5 + ["total", "end"]
        assert screen.table.item(1, 6).text() == "500.00" and screen.table.item(1, 8).text() == "1,500.00"
        assert screen.table.item(0, 8).text() == "1,000.00" and screen.table.columnSpan(0, 0) == 6
        assert screen.table.item(7, 8).text() == "1,000.00" and "BNK-001-01" in screen.title_label.text()
        # المسودات
        screen.drafts_check.setChecked(True)
        assert screen.cards["end"][0].text() == "8,777.00" and "شامل المسودات" in screen.summary_label.text()
        screen.drafts_check.setChecked(False)
        # البحث
        screen.find_edit.setText("سداد")
        screen.run()
        assert len([r for r in screen.table.rows if r["kind"] == "line"]) == 1
        assert "(فلتر)" in screen.count_label.text()
        screen.find_edit.clear()
        assert len([r for r in screen.table.rows if r["kind"] == "line"]) == 5
        # الفترات السريعة
        screen.to_edit.setDate(screen.to_edit.date().__class__(2026, 3, 31))
        chip = next(b for b in screen.period_buttons.buttons() if b.property("value") == "month")
        chip.click()
        assert screen.filters()["date_from"] == dt.date(2026, 3, 1) and screen.result["prev"] == 1300
        # دبل كليك ← القيد اليدوي
        line = next(r for r, row in enumerate(screen.table.rows) if row.get("entry_id") == e["T1"])
        screen._on_double_click(line, 0)
        assert opened == [("journal_entries", None), ("load", e["T1"])]
        # التصدير
        target = tmp_path / "bank.xlsx"
        monkeypatch.setattr("app.ui.screens.cash_statement_screen.QFileDialog.getSaveFileName",
                            lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        assert target.exists() and "اتصدّر" in env["shown"][-1]
        from openpyxl import load_workbook

        ws = load_workbook(target).active
        assert [c.value for c in ws[1]][:3] == ["التاريخ", "نوع المستند", "رقم المستند"]   # من غير «الحساب»
        assert [c.value for c in ws[1]][5:7] == ["إيداعات", "سحوبات"]
    finally:
        screen.close()
        screen.deleteLater()



def test_screen_columns(env, monkeypatch, tmp_path):
    """«⚙ الأعمدة»: إخفاء / إظهار · الحفظ للمستخدم · الافتراضي · الـ span · الإكسل بالظاهر بس."""
    from tests.helpers import check_column_chooser

    screen = make_screen(env)
    try:
        check_column_chooser(screen, lambda: make_screen(env), bid(env["db"], "BNK-001-01"), "bank_account_code", tmp_path, monkeypatch)
    finally:
        screen.close()
        screen.deleteLater()

def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.bank_statement.view"})
    screen = make_screen(env)
    try:
        assert screen.result is not None and not screen.export_button.isEnabled()
        assert not screen.print_button.isEnabled()
        screen._make_preview = lambda *_args: pytest.fail("Preview requires bank export permission")
        screen.preview_report()
    finally:
        screen.close()
        screen.deleteLater()


def test_menu_and_registry(env):
    from app.services import navigation_service as nav
    from app.services import permission_registry as reg
    from app.ui.screen_registry import SCREEN_FACTORIES

    target = reg.find_target("rep", "bank_statement")
    assert target.kind == "report" and target.action_codes() == ("view", "export")
    assert "bank_statement" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "bank_statement")
    assert item is not None and item["module"] == "rep" and item["title"] == "كشف حساب بنك"


def test_bank_print_uses_screen_scope_filters_columns_and_full_result(env, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog
    from app.printing import cash_statement
    from app.printing.reports import visual
    from app.services.company_service import CompanyService
    from tests.helpers import intercept_statement_preview

    db = env["db"]
    CompanyService(db).seed_logo()
    monkeypatch.setattr("app.ui.screens.cash_statement_screen.PAGE_SIZE", 1)
    screen = make_screen(env)
    target = tmp_path / "bank.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(target), ""))
    snapshots, labels = [], []
    original = cash_statement.text

    def capture(pdf, x, y, value, *args, **kwargs):
        labels.append(value)
        return original(pdf, x, y, value, *args, **kwargs)

    def save(preview):
        snapshots.append(preview.data)
        preview.save_pdf()

    def issue():
        labels.clear()
        n = len(snapshots)
        screen.print_button.click()
        assert len(snapshots) == n + 1, env["shown"]
        assert target.read_bytes() == snapshots[-1]
        assert all(s in labels for s in ("كشف حساب بنك", "الإيداعات", "السحوبات", "إيداعات", "سحوبات"))
        assert not any(s in labels for s in ("المقبوضات", "المدفوعات", "توقيع", "المراجع", "أمين الخزينة"))
        return "\n".join(labels)

    intercept_statement_preview(monkeypatch, save)
    monkeypatch.setattr(cash_statement, "text", capture)
    try:
        assert screen.print_button.isEnabled() and screen.print_button.isVisibleTo(screen)
        assert screen.result["pages"] == 4
        screen._go_page(2)
        all_text = issue()
        assert "الحساب" in labels and "1,350.00" in labels
        assert "BNK-001-01" in labels and "BNK-002-01" in labels
        for row in lines_of(env["service"].statement(None, Y0, Y1, page_size=None)):
            assert labels.count(row["doc_no"]) == 1
        assert "01/03/2026" not in all_text  # التحويل الداخلي مستبعد
        screen.group_combo.setCurrentIndex(1)
        bank_text = issue()
        assert "1,100.00" in labels and "BNK-002-01" not in bank_text
        assert visual("البنك الأهلي المصري") in bank_text
        screen.currency_combo.setCurrentIndex(screen.currency_combo.findData("USD"))
        currency_text = issue()
        assert "USD" in currency_text and "100.00" in labels and "BNK-001-02" in labels
        screen.currency_combo.setCurrentIndex(0)
        screen.group_combo.setCurrentIndex(0)
        screen.account_edit.set_value(bid(db, "BNK-001-01"))
        single = issue()
        assert "الحساب" not in labels and "BNK-001-01" in single
        assert visual("البنك الأهلي المصري") in single
        assert "01/03/2026" in labels and "1,000.00" in labels
        screen.set_column_visible("party", False)
        screen.drafts_check.setChecked(True)
        issue()
        assert "الطرف" not in labels and "8,777.00" in labels
        screen.drafts_check.setChecked(False)
        screen.find_edit.setText("سداد")
        screen.type_combo.setCurrentIndex(1)
        screen.run()
        issue()
        assert "05/02/2026" in labels and "10/01/2026" not in labels
        assert "1,300.00" in labels and "1,000.00" in labels and labels.count("600.00") == 4
        screen.find_edit.clear()
        screen.from_edit.setDate(screen.from_edit.date().__class__(2026, 2, 1))
        screen.run()
        issue()
        assert "1,500.00" in labels and "10/01/2026" not in labels
        screen.find_edit.setText("كلمة غير موجودة")
        screen.run()
        issue()
        assert "لا توجد حركات مطابقة" in labels and "1,000.00" in labels
        assert not env["shown"]
    finally:
        screen.close()
        screen.deleteLater()


def test_bank_print_long_rows_balances_and_repeated_header(qapp, temp_db, monkeypatch):
    from app.printing import cash_statement
    from app.printing.header import CompanyLogo
    from app.services.company_service import CompanyService
    from app.ui.common.report_preview import ReportPreview
    from mockups.phase12.printing.bank import preview, sample

    company = CompanyService(temp_db)
    company.seed_logo()
    calls, logos = {}, []
    original, draw = cash_statement.text, CompanyLogo.draw

    def capture(pdf, x, y, value, *args, **kwargs):
        calls.setdefault(pdf.getPageNumber(), []).append((x, y, value))
        return original(pdf, x, y, value, *args, **kwargs)

    def logo(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        return draw(self, pdf, *args)

    monkeypatch.setattr(cash_statement, "text", capture)
    monkeypatch.setattr(CompanyLogo, "draw", logo)
    dialog = ReportPreview(None, "كشف حساب بنك", preview(company, long=True))
    try:
        doc = dialog.document
        assert doc.pageCount() > 3 and logos == list(range(1, doc.pageCount() + 1))
        result = sample(long=True)
        carry = result["prev"]
        entries = {r["doc_no"]: r for r in result["rows"]}
        seen = []
        for number, cells in calls.items():
            size = doc.pagePointSize(number - 1)
            assert size.width() > size.height()
            values = [s for _, _, s in cells]
            assert all(s in values for s in ("كشف حساب بنك", "إيداعات", "سحوبات", "البيان"))
            assert not any("توقيع" in s or "أمين الخزينة" in s or "المراجع" in s for s in values)
            label = "رصيد أول المدة" if number == 1 else "رصيد منقول من الصفحة السابقة"
            y = min(y for _, y, s in cells if s == label)
            assert any(pos == y and s == f"{carry:,.2f}" for _, pos, s in cells)
            for value in values:
                if value in entries:
                    seen.append(value)
                    row = entries[value]
                    carry += row["debit"] - row["credit"]
                    assert f"{carry:,.2f}" in values
            assert values.count("إجمالي الفترة ورصيد آخر المدة") == int(number == doc.pageCount())
        assert seen == list(entries) and carry == result["end"]
        full = " ".join(s for cells in calls.values() for _, _, s in cells)
        assert all(full.count(f"REF-{i:03d}") == 1 for i in range(1, 47))
    finally:
        dialog.close()
        dialog.deleteLater()
