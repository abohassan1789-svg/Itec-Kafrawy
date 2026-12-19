"""النموذج الخامس على قاعدة مؤقتة ببيانات محاسبية وهمية."""

import datetime as dt
import gc
import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import load_workbook
from PySide6.QtWidgets import QApplication

from app.database import migrator
from app.security.session import SESSION
from app.services import navigation_service
from app.services.auth_service import AuthService, DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from app.services.balance_sheet_service import BalanceSheetService
from app.services.cash_flow_service import CashFlowService
from app.services.errors import BusinessError, PermissionDenied
from app.services.permissions_sync_service import PermissionsSyncService
from app.ui.common import messages
from app.ui.screen_registry import SCREEN_FACTORIES
from app.ui.screens import cash_flow_screen as ui
from tests.helpers import check_custom_plans, random_cash_entries

START, END = dt.date(2026, 1, 1), dt.date(2026, 12, 31)


def post(db, date, desc, lines, source="manual", draft=False):
    # السطر زوج (الكود، مدين موجب / دائن سالب).
    year = db.fetch_value("SELECT id FROM core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date", [date])
    entry = db.fetch_value(
        "INSERT INTO acc.journal_entries(entry_date,fiscal_year_id,description,source_type,source_id,source_no) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
        [date, year, desc, source, 1 if source != "manual" else None, "RC-01" if source != "manual" else None])
    for n, (code, amount) in enumerate(lines, 1):
        db.execute("INSERT INTO acc.journal_lines(entry_id,line_no,account_id,debit,credit) "
                   "VALUES (%s,%s,(SELECT id FROM acc.accounts WHERE code=%s),%s,%s)",
                   [entry, n, code, max(amount, 0), max(-amount, 0)])
    if not draft:
        db.execute("UPDATE acc.journal_entries SET status='posted' WHERE id=%s", [entry])
    return entry


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def env(qapp, temp_db, monkeypatch):
    db = temp_db
    migrator.migrate(db)
    db.execute("INSERT INTO core.fiscal_years(year_code,start_date,end_date) VALUES "
               "('2025','2025-01-01','2025-12-31'),('2026','2026-01-01','2026-12-31')")
    AuthService(db).seed_admin()
    PermissionsSyncService(db).sync()
    SESSION.clear()
    assert AuthService(db).login(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD).ok
    notes = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: pytest.fail(str(exc)))
    for key in ("warn", "info"):
        monkeypatch.setattr(messages, key, lambda _p, _t, text: notes.append(text))
    db.execute("INSERT INTO acc.accounts (code,name_ar,parent_id,is_leaf,account_type,nature,classification,cash_flow) "
               "VALUES ('36','تمويل تجريبي',(SELECT id FROM acc.accounts WHERE code='3'),true,'equity','cr',"
               "'equity','fin')")
    post(db, "2025-12-31", "رصيد قديم", [("110101", 1000), ("36", -1000)])
    post(db, START, "تحويل داخلي", [("110101", -500), ("110201", 500)])
    post(db, START, "مبيعات", [("110101", 800), ("4101", -800)], "sales_receipt")
    post(db, "2026-02-01", "أصل بالتقسيط", [("1202", 300), ("110201", -100), ("2102", -200)])
    post(db, "2026-03-01", "تمويل", [("110201", 150), ("36", -150)])
    post(db, "2026-03-01", "تحويل بعمولة", [("110201", -205), ("110101", 200), ("5202", 5)])
    post(db, "2026-03-01", "بيع آجل", [("1104", 300), ("4101", -300)])
    post(db, END, "مسودة", [("110101", 999), ("4101", -999)], draft=True)
    yield SimpleNamespace(db=db, svc=CashFlowService(db), notes=notes)
    SESSION.clear()
    gc.collect()


def movements(result):
    return [r for r in result["rows"] if r["kind"] == "line"]


def test_balance_transfers_and_document_numbers(env):
    result = env.svc.report(START, END)
    assert result["opening"] == 1000 and result["receipts"] == 950 and result["payments"] == 105
    assert result["difference"] == 0 and result["net"] == 845
    assert result["closing"] == BalanceSheetService(env.db).statement(END)["totals"]["cash"] == 1845
    lines = movements(result)
    assert len(lines) == result["matches"] == 4
    assert lines[0]["entry_no"] == "RC-01"
    assert [r["activity"] for r in lines] == ["op", "inv", "fin", "op"]
    assert [r["balance"] for r in lines] == [1800, 1700, 1850, 1845]
    assert lines[-1]["payment"] == 5
    assert result["rows"][0]["kind"] == "opening" and result["rows"][-1]["kind"] == "grand"


def test_filtering_and_paging_preserve_company_balance(env):
    first = env.svc.report(END, START, page_size=2)
    second = env.svc.report(START, END, page=2, page_size=2)
    assert first["pages"] == second["pages"] == 2
    assert first["rows"] + [{**r, "id": r["id"]+3} for r in second["rows"]] == env.svc.report(START, END)["rows"]
    assert env.svc.report(START, END, page=9, page_size=2)["page"] == 1
    bank = next(a["id"] for a in env.svc.accounts() if a["code"] == "110201")
    for filters in ({"activity": "inv"}, {"direction": "out", "account_id": bank, "search": "بالتقسيط"}):
        result = env.svc.report(START, END, **filters)
        assert result["matches"] == 1 and result["shown_net"] == -100
        assert result["receipts"] == 950 and result["closing"] == 1845
        assert movements(result)[0]["balance"] == 1700
    empty = env.svc.report(START, END, search="مستحيل")
    assert empty["matches"] == 0 and empty["closing"] == 1845 and empty["shown_net"] == 0
    assert env.svc.report(dt.date(2026, 4, 1), END)["opening"] == 1845
    assert env.svc.default_period(dt.date(2026, 2, 2)) == (START, dt.date(2026, 2, 28))


def test_compound_split_and_unclassified(env):
    post(env.db, END, "قيد مركب", [("110101", -155), ("1202", 150), ("5202", 5)])
    post(env.db, END, "بند غير مصنف", [("110101", 20), ("34", -20)])
    result = env.svc.report(END, END)
    assert result["payments"] == 155 and result["receipts"] == 20 and result["difference"] == 0
    assert {r["activity"]: r["movement"] for r in movements(result)} == {"inv": -150, "op": -5, "none": 20}
    assert env.svc.report(END, END, activity="op")["shown_out"] == 5


def test_manual_entry_with_both_cash_directions(env):
    post(env.db, END, "بيع وإيجار", [("110101", 75), ("4101", -75), ("5202", 75), ("110201", -75)])
    result = env.svc.report(END, END)
    assert result["receipts"] == result["payments"] == 75 and result["difference"] == 0
    assert [r["balance"] for r in movements(result)] == [1920, 1845]


def test_revaluation_and_opening_are_not_receipts(env):
    post(env.db, END, "تسوية", [("110201", 42), ("4101", -42)], "fx_revaluation")
    post(env.db, END, "افتتاحي", [("110101", 10), ("34", -10)], "opening_balance")
    result = env.svc.report(END, END, direction="adjustment")
    assert result["adjustments"] == 52 and result["receipts"] == result["payments"] == 0
    assert result["matches"] == 2 and result["closing"] == 1897 and result["difference"] == 0



def test_two_line_and_longer_entries_follow_the_same_rules(env):
    """القيد اللي من سطرين ليه طريق سريع — لازم يطلع زي نفس الحركة لما تتكتب بسطر زيادة."""
    post(env.db, END, "مصروف", [("5202", 50), ("110101", -50)])
    post(env.db, END, "مصروف بسطرين", [("5202", 30), ("5202", 20), ("110101", -50)])
    post(env.db, END, "تمويل", [("110201", -70), ("36", 70)])
    post(env.db, END, "تمويل بسطرين", [("110201", -70), ("36", 40), ("36", 30)])
    post(env.db, END, "تحويل", [("110101", 9), ("110201", -9)])
    lines = movements(env.svc.report(END, END))
    assert [(r["activity"], r["movement"], r["counterpart"], r["accounts"]) for r in lines] == [
        (r["activity"], r["movement"], r["counterpart"], r["accounts"]) for r in (lines[0], lines[0], lines[2], lines[2])]
    assert [r["activity"] for r in lines] == ["op", "op", "fin", "fin"] and lines[2]["counterpart"] == "تمويل تجريبي"
    assert [r["balance"] for r in lines] == [1795, 1745, 1675, 1605]


@pytest.mark.parametrize("filters", [{}, {"activity": "op"}, {"direction": "out"}, {"search": "بيان"},
                                     {"search": "حركة", "direction": "in"}])
def test_pages_equal_the_whole_statement(env, filters):
    """أي حجم صفحة: الصفحات ورا بعض = القائمة كلها، والرصيد ماشي سطر سطر، والإجماليات = جمع السطور."""
    random_cash_entries(env.db)
    full = env.svc.report(START, END, page_size=None, **filters)
    lines = movements(full)
    assert len(lines) == full["matches"] > 20 and full["difference"] == 0
    assert full["shown_in"] == sum(r["receipt"] for r in lines) and full["shown_out"] == sum(r["payment"] for r in lines)
    if not filters:
        balance = full["opening"]
        for row in lines:
            balance += row["movement"]
            assert row["balance"] == balance
        assert balance == full["closing"]
    strip = lambda rows: [{k: v for k, v in r.items() if k != "id"} for r in rows]  # noqa: E731
    for size in (1, 7, 40):
        pages = [env.svc.report(START, END, page=n, page_size=size, **filters) for n in range(1, -(-len(lines) // size) + 1)]
        assert strip([r for p in pages for r in p["rows"]]) == strip(full["rows"])


def test_repeated_use_keeps_planning_for_the_filters(env):
    check_custom_plans(env.db, lambda: env.svc.report(START, END))


def test_permission_and_menu(env):
    assert "cash_flow" in SCREEN_FACTORIES
    assert navigation_service.find_item(navigation_service.menu_tree(SESSION.can), "cash_flow")["module"] == "rep"
    assert env.db.fetch_value("SELECT count(*) FROM sec.permissions WHERE target_code='cash_flow'") == 2
    for bad in ({"activity": "invalid"}, {"direction": "bad"}, {"account_id": -1}, {"page_size": 0}):
        with pytest.raises(BusinessError):
            env.svc.report(START, END, **bad)
    SESSION.start({"id": 1, "username": "clerk"}, set())
    with pytest.raises(PermissionDenied):
        env.svc.report(START, END)
    with pytest.raises(PermissionDenied):
        env.svc.accounts()


def test_screen_and_excel(env, monkeypatch, tmp_path, qapp):
    opened = []
    journal = SimpleNamespace(mode="view", load=lambda i: opened.append(i))
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    screen = ui.CashFlowScreen(env.svc, opener=lambda name: journal if name == "journal_entries" else None, today=END)
    try:
        screen.resize(1280, 760)
        screen.show()
        qapp.processEvents()
        assert screen.result["matches"] == 4 and screen.result["pages"] == 2
        assert screen.shown_keys() == list(screen.DEFAULT_COLUMNS)
        assert "1,845.00" in screen.cards["closing"][0].text()
        screen._on_double_click(1, 1)
        assert opened == [screen.table.rows[1]["entry_id"]]
        journal.mode = "edit"
        screen._on_double_click(2, 1)
        assert len(opened) == 1 and env.notes
        screen.next_button.click()
        assert screen.page == 2 and screen.table.rows[-1]["kind"] == "grand"
        screen.set_column_visible("activity_name", True)
        assert "activity_name" in screen.prefs.get_safe("cash_flow.columns")
        path = tmp_path / "cash_flow.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(path), ""))
        screen.export_excel()
        book = load_workbook(path)
        sheet = book.active
        assert sheet.max_row == 7 and sheet.max_column == 8
        assert sheet.cell(3, 2).value == "RC-01" and sheet.cell(6, 8).value == "1,845.00"
        book.close()
        screen.direction_combo.setCurrentIndex(screen.direction_combo.findData("out"))
        assert screen.page == 1 and screen.result["shown_net"] == -105
        screen._set_period("month")
        assert screen.result["matches"] == 0
    finally:
        screen.close()


def test_only_view_cannot_export_or_open_journal(env):
    SESSION.start({"id": 1, "username": "clerk"}, {"rep.cash_flow.view"})
    screen = ui.CashFlowScreen(env.svc, opener=lambda _key: pytest.fail("opened journal"), today=END)
    try:
        assert not screen.export_button.isEnabled()
        screen._on_double_click(1, 1)
        assert "صلاحية" in env.notes[-1]
    finally:
        screen.close()


def test_open_posted_automatic_and_manual_entries(env):
    from app.services.journal_service import JournalService
    from app.ui.screens.journal_entries_screen import JournalEntriesScreen

    journal = JournalEntriesScreen(JournalService(env.db))
    screen = ui.CashFlowScreen(env.svc, opener=lambda name: journal, today=END)
    try:
        for line in movements(screen.result)[:2]:
            screen.open_row(line)
            assert journal.current_id == line["entry_id"]
            assert journal.current_record["status"] == "posted"
            assert journal.number_edit.text() == line["entry_no"]
            assert journal.lines_table.rowCount() >= 2
    finally:
        screen.close()
        journal.close()
