import datetime as dt

import pytest
from openpyxl import load_workbook

from app.security.session import SESSION
from app.services import trial_balance_report_service as report
from app.services.errors import PermissionDenied
from app.services.year_closing_service import YearClosingService
from app.ui.screen_registry import SCREEN_FACTORIES
from app.ui.screens import trial_balance_report_screen as ui
from tests.test_account_statement import entry, one
from tests.test_trial_balance import env, qapp, FEB, Y1


def setup_report(env):
    db = env["db"]
    other = one(db, "INSERT INTO party.customers (code,name_ar,group_id,currency_code) VALUES "
                    "('7','عميل إضافي',(SELECT group_id FROM party.customers WHERE code='0'),'EGP') RETURNING id")
    entry(db, "2026-03-01", "دفعة", [("110101", 200, 0), ("1103", 0, 200, other)])
    return report.TrialBalanceReportService(db)


def test_levels_and_customers(env):
    service = setup_report(env)
    res = service.report(FEB, Y1)
    assert res["balanced"] and res["grand"] == env["service"].trial_balance(FEB, Y1)["grand"]
    for level in range(1, 5):
        view = report.display(res, level)
        assert all(r["level"] == level or (r["is_leaf"] and r["level"] < level) for r in view["rows"][:-1])
        assert report.add_totals(view["rows"][:-1]) == res["grand"]
        opened = report.display(res, level, res["customer_path"])
        assert view["totals"] == opened["totals"] == res["grand"]
        assert report.display(res, level, view["branches"])["totals"] == res["grand"]
        control = next(r for r in opened["rows"] if r.get("code") == "1103")
        people = [r for r in opened["rows"] if r["kind"] == "customer"]
        assert len(people) == 2
        assert sorted(r["end"] for r in people) == [-200, 1200]
        assert sum(r["end"] for r in people) == control["end"] == 1000
        assert sum(r["credit"] for r in people) == control["credit"] == 500
    view = report.display(res, 1, keyword="إضافي")
    assert view["totals"]["ed"] == 1000
    assert any(r["kind"] == "customer" for r in view["rows"])
    assert report.display(res, account_type="asset")["totals"]["ed"] == 1900
    assert report.display(res, show_zero=True)["count"] > report.display(res)["count"]
    assert report.display(res, keyword="غير موجود")["count"] == 0


def test_control_balance_without_customer_keeps_its_row(env):
    """حركة على حساب العملاء من غير عميل (بيانات قديمة) ليها سطر «غير منسوب لعميل» برصيدها، والعملاء زي ما هم."""
    db = env["db"]
    service = setup_report(env)
    before = {c["customer_id"]: c["end"] for items in service.report(FEB, Y1)["parties"].values() for c in items}
    assert None not in before
    entry_id = one(db, "SELECT e.id FROM acc.journal_entries e JOIN acc.journal_lines l ON l.entry_id = e.id "
                       "JOIN acc.accounts a ON a.id = l.account_id WHERE a.code = '1103' AND l.credit = 200")
    with db.atomic() as tx:                                # القاعدة بتمنعها في الإدخال العادي
        tx.execute("SET LOCAL session_replication_role = replica")
        tx.execute("UPDATE acc.journal_lines SET customer_id = NULL WHERE entry_id = %s", [entry_id])
    rows = [c for items in service.report(FEB, Y1)["parties"].values() for c in items]
    orphan = [c for c in rows if c["customer_id"] is None]
    assert len(orphan) == 1 and orphan[0]["name"] == "غير منسوب لعميل"
    assert orphan[0]["credit"] == 200 and orphan[0]["end"] == -200
    assert {c["customer_id"]: c["end"] for c in rows if c["customer_id"]} == {
        k: (0 if v == -200 else v) for k, v in before.items()}


def test_statement_and_permissions(env, monkeypatch):
    service = setup_report(env)
    db = env["db"]
    entry(db, "2026-04-01", "حركة تانية", [("1103", 100, 0, env["ids"]["A"]), ("4101", 0, 100)])
    res = service.report(FEB, Y1)
    row = next(c for items in res["parties"].values() for c in items if c["customer_id"] == env["ids"]["A"])
    monkeypatch.setattr(report, "PAGE_SIZE", 1)
    lines, more = service.statement(res, row)
    assert more and lines[0]["balance"] == 1200
    lines, more = service.statement(res, row, 2)
    assert not more and lines[0]["balance"] == row["end"] == 1300
    SESSION.start({"id": 1, "username": "user"}, {"rep.trial_balance_report.view"})
    assert service.report(FEB, Y1)["balanced"]
    with pytest.raises(PermissionDenied):
        service.statement(res, row)
    SESSION.start({"id": 1, "username": "user"}, {"acc.trial_balance.view"})
    with pytest.raises(PermissionDenied):
        service.report(FEB, Y1)


def test_real_closing(env):
    service = setup_report(env)
    YearClosingService(env["db"]).close_year(one(env["db"], "SELECT id FROM core.fiscal_years WHERE year_code='2025'"))
    for closed in (False, True):
        for start, end in ((dt.date(2025, 1, 1), dt.date(2025, 12, 31)), (FEB, Y1)):
            res = service.report(start, end, include_closing=closed)
            assert res["grand"] == env["service"].trial_balance(start, end, include_closing=closed)["grand"]
            assert res["balanced"]


def test_screen(env, qapp, monkeypatch, tmp_path):
    assert "trial_balance_report" in SCREEN_FACTORIES
    service = setup_report(env)
    screen = ui.TrialBalanceReportScreen(service, today=Y1)
    try:
        screen.setAttribute(ui.Qt.WA_DontShowOnScreen)
        screen.resize(1350, 830)
        screen.show()
        qapp.processEvents()
        assert screen.result, env["shown"]
        assert screen.level == 2 and len(screen.shown_columns()) == 7
        screen.levels.button(1).click()
        assert screen.level == 1
        screen.show_customers()
        rows = screen.table.rows
        index = next(i for i, r in enumerate(rows) if r.get("code") == "1103")
        assert rows[index]["opened"] and rows[index]["count"] == 2
        screen._click(index, 0)
        assert not screen.table.rows[index]["opened"]
        screen.find_edit.setText("إضافي")
        dialogs = []
        monkeypatch.setattr(ui.QDialog, "exec", lambda dlg: dialogs.append(dlg.findChild(ui.DataTable).rows))
        screen._click(next(i for i, r in enumerate(screen.table.rows) if r.get("customer_id") and r["code"] == "7"), 0)
        assert dialogs[0][-1]["balance"] == -200
        screen.set_level(2)
        screen.show_customers()
        screen.set_column_visible("td", True)
        screen.closed.setChecked(True)
        assert screen.result["include_closing"]
        path = tmp_path / "balance.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        screen.export_excel()
        sheet = load_workbook(path).active
        assert sheet.max_column == 8
        assert any("عميل إضافي" in str(r[0]) for r in sheet.values)
        assert sheet.cell(sheet.max_row, 1).value == "الإجمالي"
    finally:
        screen.close()
        screen.deleteLater()


def test_bug01_printable_balance_rejects_invalid_dates(env, qapp, monkeypatch):
    from PySide6.QtTest import QTest
    from unittest.mock import Mock

    service = setup_report(env)
    screen = ui.TrialBalanceReportScreen(service, today=Y1)
    try:
        query = Mock(wraps=service.report)
        monkeypatch.setattr(service, "report", query)
        edit = screen.to_edit
        previous = edit.date()
        edit.setCurrentSection(edit.Section.DaySection)
        QTest.keyClicks(edit, "29/02/2025")
        screen.run()
        screen.refresh_list()
        assert not query.called and screen.result is None
        screen.preview_report()
        screen.export_excel()
        assert not query.called and screen.result is None and not screen.table.rows and not screen.view
        assert not screen.print_button.isEnabled() and not screen.export_button.isEnabled()
        edit.setDate(previous)
        assert query.call_count == 1 and screen.result and screen.print_button.isEnabled()
    finally:
        screen.deleteLater()
