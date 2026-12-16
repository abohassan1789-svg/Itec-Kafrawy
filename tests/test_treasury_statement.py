"""اختبارات تقرير «💵 كشف حساب خزينة» (المرحلة 12 — النموذج 2): الرصيد السابق · الرصيد الجاري · كل الخزائن
والتحويل بين خزنتين · فلتر العملة · المسودات · الطرف · نوع المستند والبحث · الصفحات · الصلاحيات · جهاز تاني
بيرحّل في نفس الوقت · الشاشة والقايمة."""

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
from app.security.session import SESSION
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME, AuthService
from app.services.errors import BusinessError, PermissionDenied
from app.services.permissions_sync_service import PermissionsSyncService
from app.services.treasury_statement_service import TreasuryStatementService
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
    cus = one(db, "SELECT id FROM party.customers WHERE code = '0'")
    sup = one(db, "SELECT id FROM party.suppliers ORDER BY seq LIMIT 1")
    e = {
        "OLD": entry(db, "2025-12-20", "رصيد قديم", [("110101", 1000, 0), ("4101", 0, 1000)]),
        "R1": entry(db, "2026-01-10", "تحصيل من العميل", [("110101", 500, 0), ("1103", 0, 500, cus)]),
        "P1": entry(db, "2026-02-05", "سداد للمورد", [("2101", 200, 0, sup), ("110101", 0, 200)]),
        "T1": entry(db, "2026-03-01", "تحويل لخزنة الفرع", [("110102", 300, 0), ("110101", 0, 300)]),
        "X1": entry(db, "2026-03-10", "مصروف الفرع", [("5202", 50, 0), ("110102", 0, 50)]),
        "B1": entry(db, "2026-04-01", "إيداع في البنك", [("110201", 100, 0), ("110101", 0, 100)]),
        "D1": entry(db, "2026-04-15", "مسودة قبض", [("110101", 7777, 0), ("4101", 0, 7777)], post=False),
        "N1": entry(db, "2027-01-05", "السنة الجاية", [("110101", 9, 0), ("4101", 0, 9)], post=False),
    }
    yield {"db": db, "shown": shown, "service": TreasuryStatementService(db), "cus": cus, "sup": sup, "e": e}
    SESSION.clear()
    gc.collect()


def one(db, sql, *params):
    return db.fetch_value(sql, list(params))


def entry(db, d, desc, lines, post=True):
    """قيد يدوي بالـ SQL (ولو post ← يترحّل وياخد رقم JV)."""
    year = one(db, "SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date", d)
    if year is None:
        return None
    eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, %s, %s) "
                  "RETURNING id", d, year, desc)
    for n, line in enumerate(lines, start=1):
        code, dr, cr, *party = line
        a = db.fetch_one("SELECT id, party_kind FROM acc.accounts WHERE code = %s", [code])
        col = {"customer": "customer_id", "supplier": "supplier_id"}.get(a["party_kind"], "customer_id")
        db.execute(f"INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, {col}) "
                   "VALUES (%s, %s, %s, %s, %s, %s)", [eid, n, a["id"], dr, cr, party[0] if party else None])
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


def lines_of(res):
    return [r for r in res["rows"] if r["kind"] == "line"]


def tid(db, code):
    return one(db, "SELECT id FROM cash.treasuries WHERE code = %s", code)


# ---- الكشف -------------------------------------------------------------------
def test_single_treasury_prev_running_party(env):
    db, service = env["db"], env["service"]
    res = service.statement(tid(db, "TRS-001"), Y0, Y1)
    assert res["prev"] == 1000 and res["debit"] == 500 and res["credit"] == 600 and res["end"] == 900
    assert res["in_count"] == 1 and res["out_count"] == 3 and res["lines"] == 4
    assert [r["kind"] for r in res["rows"]] == ["prev", "line", "line", "line", "line", "total", "end"]
    ls = lines_of(res)
    assert [(r["debit"], r["credit"], r["balance"]) for r in ls] == [
        (500, 0, 1500), (0, 200, 1300), (0, 300, 1000), (0, 100, 900)]
    assert ls[0]["party"] == "عميل نقدي" or ls[0]["party_kind"] == "customer"
    assert ls[0]["party_kind_name"] == "عميل" and ls[1]["party_kind"] == "supplier"
    assert ls[2]["party"] == "" and ls[0]["doc_no"] == "JV-2026-00001" and not ls[0]["is_draft"]
    assert ls[0]["treasury_code"] == "TRS-001" and ls[0]["entry_id"] == env["e"]["R1"]
    # من فبراير ← الرصيد السابق = 1500
    res = service.statement(tid(db, "TRS-001"), dt.date(2026, 2, 1), Y1)
    assert res["prev"] == 1500 and res["end"] == 900 and len(lines_of(res)) == 3
    # «إلى» قبل «من» بيتقلب · خزنة مش موجودة ← رسالة
    assert service.statement(tid(db, "TRS-001"), Y1, Y0)["date_from"] == Y0
    with pytest.raises(BusinessError, match="مش موجودة"):
        service.statement(99999, Y0, Y1)


def test_all_treasuries_hide_transfers_and_currency(env):
    db, service = env["db"], env["service"]
    res = service.statement(None, Y0, Y1)
    # التحويل 300 من الرئيسية للفرع مابيظهرش · مصروف الفرع 50 بيظهر
    assert res["is_all"] and {t["code"] for t in res["treasuries"]} == {"TRS-001", "TRS-002"}
    assert res["prev"] == 1000 and res["debit"] == 500 and res["credit"] == 350 and res["end"] == 1150
    assert [r["treasury_code"] for r in lines_of(res)] == ["TRS-001", "TRS-001", "TRS-002", "TRS-001"]
    one_by_one = sum(service.statement(tid(db, c), Y0, Y1)["end"] for c in ("TRS-001", "TRS-002"))
    assert one_by_one == res["end"]
    # العملة
    assert service.currencies() == ["EGP"]
    assert service.statement(None, Y0, Y1, currency="EGP")["end"] == 1150
    with pytest.raises(BusinessError, match="مفيش خزائن بعملة USD"):
        service.statement(None, Y0, Y1, currency="USD")


def test_drafts_checkbox(env):
    db, service = env["db"], env["service"]
    t1 = tid(db, "TRS-001")
    assert all(r["debit"] != 7777 for r in lines_of(service.statement(t1, Y0, Y1)))
    res = service.statement(t1, Y0, Y1, include_drafts=True)
    draft = [r for r in lines_of(res) if r["is_draft"]]
    assert len(draft) == 1 and draft[0]["debit"] == 7777 and draft[0]["doc_no"].startswith("مسودة")
    assert draft[0]["doc_type_name"].startswith("مسودة")
    assert res["end"] == 900 + 7777


def test_type_summary_and_view_filters(env):
    db, service = env["db"], env["service"]
    t1 = tid(db, "TRS-001")
    res = service.statement(t1, Y0, Y1)
    assert len(res["by_type"]) == 1 and res["by_type"][0]["source_type"] == "manual"
    assert res["by_type"][0]["lines"] == 4 and res["by_type"][0]["debit"] == 500
    # البحث فلتر عرض: الرصيد الجاري والإجماليات زي ما هم
    found = service.statement(t1, Y0, Y1, search="سداد")
    ls = lines_of(found)
    assert len(ls) == 1 and ls[0]["credit"] == 200 and ls[0]["balance"] == 1300
    assert found["end"] == 900 and found["filtered"] and "من غير الفلتر" in found["rows"][-2]["label"]
    assert len(lines_of(service.statement(t1, Y0, Y1, search="عميل نقدي"))) == 1    # بالطرف
    assert lines_of(service.statement(t1, Y0, Y1, source_type="sales_invoice")) == []
    assert len(lines_of(service.statement(t1, Y0, Y1, source_type="manual"))) == 4


def test_paging(env):
    db, service = env["db"], env["service"]
    t1 = tid(db, "TRS-001")
    p1 = service.statement(t1, Y0, Y1, page=1, page_size=3)
    assert p1["pages"] == 2 and [r["kind"] for r in p1["rows"]] == ["prev", "line", "line", "line"]
    p2 = service.statement(t1, Y0, Y1, page=2, page_size=3)
    assert [r["kind"] for r in p2["rows"]] == ["carry", "line", "total", "end"]
    assert p2["rows"][0]["balance"] == 1000 and p2["rows"][1]["balance"] == 900
    assert service.statement(t1, Y0, Y1, page=1, page_size=None)["pages"] == 1


def test_permissions(env):
    db, service = env["db"], env["service"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"acc.account_statement.view"})               # صلاحية كشف الحساب مش كفاية
    with pytest.raises(PermissionDenied):
        service.statement(None, Y0, Y1)
    with pytest.raises(PermissionDenied):
        service.treasuries()
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.treasury_statement.view"})
    assert service.statement(None, Y0, Y1)["end"] == 1150
    codes = {r["permission_code"] for r in db.fetch_all(
        "SELECT permission_code FROM sec.permissions WHERE permission_code LIKE 'rep.treasury_statement.%%'")}
    assert codes == {"rep.treasury_statement.view", "rep.treasury_statement.export"}


def test_other_device_posts_meanwhile(env, monkeypatch):
    """جهاز تاني بيرحّل وإحنا بنقرا: الكشف متطابق مع نفسه (لقطة واحدة) ومابيقفلش على التاني."""
    db = env["db"]
    other = Database(db.settings)
    try:
        service = TreasuryStatementService(db)
        real = service.repository.previous_balance
        posted: list[int] = []

        def prev_then_post(*args, **kwargs):
            value = real(*args, **kwargs)
            if not posted:
                posted.append(entry(other, "2026-05-01", "من جهاز تاني", [("110101", 250, 0), ("4101", 0, 250)]))
            return value

        monkeypatch.setattr(service.repository, "previous_balance", prev_then_post)
        res = service.statement(tid(db, "TRS-001"), Y0, Y1)
        assert posted and res["end"] == 900 and len(lines_of(res)) == 4
        monkeypatch.setattr(service.repository, "previous_balance", real)
        assert service.statement(tid(db, "TRS-001"), Y0, Y1)["end"] == 1150
    finally:
        other.close()


def test_default_period(env):
    service = env["service"]
    assert service.default_period(dt.date(2026, 5, 3)) == (Y0, Y1)
    assert service.default_period(dt.date(2031, 7, 9)) == (dt.date(2031, 1, 1), dt.date(2031, 12, 31))


# ---- الشاشة ----------------------------------------------------------------
def make_screen(env, opened=None):
    from app.ui.screens.treasury_statement_screen import TreasuryStatementScreen

    opened = opened if opened is not None else []

    class FakeWindow:
        def load(self, entry_id):
            opened.append(("load", entry_id))
            return False

    def opener(key):
        opened.append((key, None))
        return FakeWindow()

    return TreasuryStatementScreen(env["service"], opener=opener)


def test_screen(env, monkeypatch, tmp_path):
    db, e = env["db"], env["e"]
    opened: list = []
    screen = make_screen(env, opened)
    try:
        # الافتراضي: كل الخزائن · السنة المالية كلها · المرحّل بس
        f = screen.filters()
        assert f["treasury_id"] is None and f["date_from"] == Y0 and f["date_to"] == Y1
        assert not f["include_drafts"] and screen.period_buttons.checkedButton().text() == "السنة كلها"
        assert not screen.new_button.isVisible() and not screen.search.isVisibleTo(screen)
        assert screen.export_button.isVisibleTo(screen) and screen.export_button.isEnabled()
        headers = [screen.table.horizontalHeaderItem(c).text() for c in range(screen.table.columnCount())]
        assert headers == ["التاريخ", "الخزنة", "نوع المستند", "رقم المستند", "البيان", "الطرف", "مقبوضات",
                           "مدفوعات", "الرصيد"]
        assert not screen.table.isColumnHidden(1)                      # كل الخزائن ← عمود «الخزنة»
        assert screen.cards["end"][0].text() == "1,150.00" and screen.cards["prev"][0].text() == "1,000.00"
        assert screen.cards["credit"][1].text() == "3 حركة"
        assert screen.type_table.rowCount() == 1 and screen.type_combo.count() == 2
        # خزنة واحدة
        screen.treasury_edit.set_value(tid(db, "TRS-001"))
        assert screen.table.isColumnHidden(1)
        rows = screen.table.rows
        assert [r["kind"] for r in rows] == ["prev", "line", "line", "line", "line", "total", "end"]
        assert screen.table.item(1, 6).text() == "500.00" and screen.table.item(1, 8).text() == "1,500.00"
        assert screen.table.item(0, 8).text() == "1,000.00" and screen.table.columnSpan(0, 0) == 6
        assert screen.table.item(6, 8).text() == "900.00" and "TRS-001" in screen.title_label.text()
        # المسودات
        screen.drafts_check.setChecked(True)
        assert screen.cards["end"][0].text() == "8,677.00" and "شامل المسودات" in screen.summary_label.text()
        screen.drafts_check.setChecked(False)
        # البحث ونوع المستند
        screen.find_edit.setText("سداد")
        screen.run()
        assert len([r for r in screen.table.rows if r["kind"] == "line"]) == 1
        assert "(فلتر)" in screen.count_label.text()
        screen.find_edit.clear()
        assert len([r for r in screen.table.rows if r["kind"] == "line"]) == 4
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
        target = tmp_path / "trs.xlsx"
        monkeypatch.setattr("app.ui.screens.treasury_statement_screen.QFileDialog.getSaveFileName",
                            lambda *_a, **_k: (str(target), ""))
        screen.export_excel()
        assert target.exists() and "اتصدّر" in env["shown"][-1]
        from openpyxl import load_workbook

        ws = load_workbook(target).active
        assert [c.value for c in ws[1]][:3] == ["التاريخ", "نوع المستند", "رقم المستند"]   # من غير «الخزنة»
    finally:
        screen.close()
        screen.deleteLater()



def test_screen_columns(env, monkeypatch, tmp_path):
    """«⚙ الأعمدة»: إخفاء / إظهار · الحفظ للمستخدم · الافتراضي · الـ span · الإكسل بالظاهر بس."""
    from tests.helpers import check_column_chooser

    screen = make_screen(env)
    try:
        check_column_chooser(screen, lambda: make_screen(env), tid(env["db"], "TRS-001"), "treasury_code", tmp_path, monkeypatch)
    finally:
        screen.close()
        screen.deleteLater()

def test_screen_export_permission(env):
    db = env["db"]
    admin_id = one(db, "SELECT id FROM sec.app_users WHERE username = %s", DEFAULT_ADMIN_USERNAME)
    SESSION.start({"id": admin_id, "username": "clerk", "is_admin": False, "full_access": False},
                  {"rep.treasury_statement.view"})
    screen = make_screen(env)
    try:
        assert screen.result is not None and not screen.export_button.isEnabled()
        assert not screen.print_button.isEnabled()
    finally:
        screen.close()
        screen.deleteLater()


def test_menu_and_registry(env):
    from app.services import navigation_service as nav
    from app.services import permission_registry as reg
    from app.ui.screen_registry import SCREEN_FACTORIES

    target = reg.find_target("rep", "treasury_statement")
    assert target.kind == "report" and target.action_codes() == ("view", "export")
    assert "treasury_statement" in SCREEN_FACTORIES
    item = nav.find_item(nav.menu_tree(SESSION.can), "treasury_statement")
    assert item is not None and item["module"] == "rep" and item["title"] == "كشف حساب خزينة"


def test_print_preview_filters_all_pages_and_save(env, monkeypatch, tmp_path):
    from app.services.company_service import CompanyService
    from tests.helpers import intercept_statement_preview
    from PySide6.QtWidgets import QFileDialog

    assert CompanyService(env["db"]).seed_logo()
    monkeypatch.setattr("app.ui.screens.cash_statement_screen.PAGE_SIZE", 1)
    screen = make_screen(env)
    target = tmp_path / "statement.pdf"
    captured = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))

    def save(preview):
        captured.append(preview.document.getAllText(0).text())
        preview.save_pdf()

    intercept_statement_preview(monkeypatch, save)
    try:
        assert screen.print_button.isEnabled()
        screen.treasury_edit.set_value(tid(env["db"], "TRS-001"))
        assert screen.result["pages"] == 4
        screen._go_page(2)
        screen.print_button.click()
        assert captured, env["shown"]
        assert all(s in captured[-1] for s in ("10/01/2026", "05/02/2026", "01/03/2026", "01/04/2026", "900.00"))
        assert target.read_bytes().startswith(b"%PDF-")
        screen.find_edit.setText("سداد")
        screen.run()
        screen.print_button.click()
        assert len(captured) == 2
        assert "05/02/2026" in captured[-1] and "10/01/2026" not in captured[-1] and "900.00" in captured[-1]
        screen.find_edit.clear()
        screen.drafts_check.setChecked(True)
        screen.print_button.click()
        assert "8,677.00" in captured[-1]
        screen.find_edit.setText("لا يوجد هذا البيان")
        screen.run()
        screen.print_button.click()
        assert len(captured) == 4 and "8,677.00" in captured[-1] and "05/02/2026" not in captured[-1]
        assert not env["shown"]
    finally:
        screen.close()
        screen.deleteLater()
