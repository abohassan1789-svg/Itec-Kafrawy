import datetime as dt

import pytest

from app.security.session import SESSION
from app.services.balance_sheet_service import BalanceSheetService
from app.services.equity_statement_service import EquityStatementService, matrix_rows
from app.services.errors import PermissionDenied
from app.services.income_statement_service import IncomeStatementService
from app.services.year_closing_service import YearClosingService
from tests.test_balance_sheet import env as balance_env
from tests.test_partner_transactions import D1, D2, D3, dist, env, income, prt, qapp, txn


def populate(env):
    db, ps = env["db"], env["ps"]
    income(db, 1000)
    ps.save_txn(None, txn(db, "capital", 300), post=True)
    ps.save_txn(None, txn(db, "capital", 100, partner="PRT-002"), post=True)
    ps.save_txn(None, txn(db, "deposit", 400, D2), post=True)
    ps.save_txn(None, txn(db, "withdrawal", 200, D2, partner="PRT-002"), post=True)
    ps.save_txn(None, txn(db, "capital", 100, D2, source_kind="current", treasury_id=None), post=True)
    ps.save_distribution(None, dist(100), post=True)
    ps.save_txn(None, txn(db, "deposit", 999))
    return EquityStatementService(db)


def reconcile(db, r):
    bs = BalanceSheetService(db).statement(r["date_to"], include_closing=r["include_closing"])
    assert sum(r["ending"].values()) == r["control"] == bs["totals"]["eq"]
    assert r["ending"]["profit"] == bs["totals"]["profit"]
    assert r["profit"] == IncomeStatementService(db).statement(r["date_from"], r["date_to"])["totals"]["npat"]
    for k in ("partner", "capital"):
        assert r["details"][k][-1]["ending"] == r["ending"][k]
    for summary in (True, False):
        rows = matrix_rows(r, summary)
        assert sum(row["total"] for row in rows[:-2]) == rows[-1]["total"]


def test_partners(env):
    svc = populate(env)
    r = svc.report(D1, D3)
    reconcile(svc.db, r)
    assert r["external"] == 600 and r["profit"] == 1000
    assert r["details"]["capital"][0]["percent"] == 80
    assert r["details"]["partner"][0]["ending"] == 350
    assert r["details"]["partner"][1]["ending"] == -170
    assert r["details"]["partner"][1]["side"] == "عليه"
    lines = svc.details(r, column="capital", partner_id=prt(svc.db))
    assert len(lines) == 2 and sum(x["amount"] for x in lines) == 400
    sub = svc.report(D2, D3, include_closing=True)
    assert not sub["include_closing"] and sub["opening"]["profit"] == 1000
    reconcile(svc.db, sub)
    SESSION.start({"id": 1, "username": "user"}, {"rep.equity_statement.view"})
    with pytest.raises(PermissionDenied):
        svc.details(r)
    SESSION.start({"id": 1, "username": "user"}, set())
    with pytest.raises(PermissionDenied):
        svc.report(D1, D3)


def test_closing(balance_env):
    db = balance_env["db"]
    svc = EquityStatementService(db)
    YearClosingService(db).close_year(db.fetch_value("SELECT id FROM core.fiscal_years WHERE year_code='2025'"))
    for closed in (False, True):
        r = svc.report(dt.date(2025, 1, 1), dt.date(2025, 12, 31), include_closing=closed)
        reconcile(db, r)
        assert r["ending"]["profit"] == (0 if closed else 1000)
        assert r["profit"] == 1000
    reconcile(db, svc.report(dt.date(2025, 1, 1), D3))

def test_screen(env, monkeypatch, tmp_path, qapp):
    from openpyxl import load_workbook
    from app.ui.screens import equity_statement_screen as ui
    from app.ui.screen_registry import SCREEN_FACTORIES

    assert "equity_statement" in SCREEN_FACTORIES
    svc = populate(env)
    assert svc.db.fetch_value("SELECT count(*) FROM sec.permissions WHERE target_code='equity_statement'") == 2
    screen = ui.EquityStatementScreen(svc, today=D3)
    try:
        screen.resize(1250, 760)
        screen.setAttribute(ui.Qt.WA_DontShowOnScreen)
        screen.show()
        qapp.processEvents()
        assert screen.tabs.currentIndex() == 0 and screen.table.rows[-1]["total"] == 1600
        assert screen.table.columnCount() == 7
        screen.summary.setCurrentIndex(1)
        assert screen.table.rows[1]["name"] == "صافي معاملات الشركاء"
        screen.to_edit.setDate(ui._qdate(D3.replace(month=12, day=31)))
        screen.closed.setChecked(True)
        screen.tabs.setCurrentIndex(1)
        assert screen.result["include_closing"] and screen.expand.currentIndex() == 2
        screen._click(1, 0)
        assert screen.expand.currentIndex() == 3
        qapp.processEvents()
        screen.set_column_visible("percent", False)
        assert "percent" not in screen.shown_keys()
        screen.reset_columns()
        dialogs = []
        monkeypatch.setattr(ui.QDialog, "exec", lambda dlg: dialogs.append(dlg.findChild(ui.DataTable).rows))
        screen._click(3, 0)
        assert dialogs[0][-1]["balance"] == 400
        path = tmp_path / "report.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        screen.export_excel()
        sheet = load_workbook(path).active
        assert sheet["A1"].value == "البيان"
        assert any("عليه" in row for row in sheet.values)
        screen.tabs.setCurrentIndex(0)
        assert screen.closed.isChecked()
        screen.export_excel()
        assert load_workbook(path).active["B1"].value == "رأس المال"
    finally:
        screen.close()


def test_zero_capital_and_extra_equity(env):
    from tests.test_account_statement import entry

    db = env["db"]
    svc = EquityStatementService(db)
    assert svc.report(D1, D2)["details"]["capital"][0]["percent"] is None
    db.execute("INSERT INTO acc.accounts (code,name_ar,parent_id,is_leaf,account_type,nature,classification,cash_flow) "
               "VALUES ('36','احتياطي',(SELECT id FROM acc.accounts WHERE code='3'),true,'equity','cr',"
               "'equity','fin')")
    entry(db, D1, "رصيد سابق", [("110101", 100, 0), ("33", 0, 100)])
    entry(db, D2, "احتياطي", [("33", 30, 0), ("36", 0, 30)])
    entry(db, D2, "مصروف", [("5202", 12, 0), ("110101", 0, 12)])
    r = svc.report(D2, D3)
    reconcile(db, r)
    assert r["opening"]["retained"] == 100 and r["ending"]["retained"] == 70
    assert r["ending"]["other"] == 30 and r["profit"] == -12
    assert r["external"] == 0


def test_sec01_equity_tab(env, remote_reader, qapp):
    from app.ui.screens.equity_statement_screen import EquityStatementScreen

    svc = populate(env)
    revoke = remote_reader(svc.PERM + ".view")
    screen = EquityStatementScreen(svc, today=D3)
    try:
        assert screen.table.rows
        revoke(svc.PERM + ".view")
        screen.tabs.setCurrentIndex(1)
        assert screen.result is None and not screen.table.rows
    finally:
        screen.deleteLater()
