"""المهندس في الدفاتر والكشوف (12ب، المرحلة 5): اسمه وفلتره في دفتر الأستاذ وكشف الحساب وكشف الخزينة والبنك.

الحركات (وهمية، فوق بيانات ``test_general_ledger``): المهندس الأول رصيد أول المدة 1,000 له · استحقاق 300 · سداد 200 من
الخزينة و100 من البنك · مسودة 50 — والتاني عليه 400 رصيد أول المدة وبس. الاتنين موقوفين بعد الحركات.
"""
import datetime as dt

import pytest
from openpyxl import load_workbook
from PySide6.QtWidgets import QFileDialog

from app.security.session import SESSION
from app.services.bank_statement_service import BankStatementService
from app.services.company_service import CompanyService
from app.services.errors import PermissionDenied
from app.services.sales_engineer_service import SalesEngineerService
from app.services.statement_service import StatementService
from app.services.treasury_statement_service import TreasuryStatementService
from tests.helpers import intercept_statement_preview
from tests.test_general_ledger import F, T, env, groups, lines_of, make_screen, one, qapp, set_period
from tests.test_project_engineer import stop

NAME, OTHER, KIND = "طارق مهندس اختبار", "مهندس عليه رصيد", "مهندس مبيعات"
JAN = dt.date(2026, 1, 1)


def move(db, day, text, lines, post=True):
    """قيد بالـ SQL — السطر: (رقم الحساب، مدين، دائن، {الأعمدة الزيادة})."""
    eid = one(db, "INSERT INTO acc.journal_entries (entry_date, fiscal_year_id, description) VALUES (%s, (SELECT id FROM "
                  "core.fiscal_years WHERE %s::date BETWEEN start_date AND end_date), %s) RETURNING id", day, day, text)
    for n, (account, debit, credit, extra) in enumerate(lines, start=1):
        data = {"entry_id": eid, "line_no": n, "account_id": account, "debit": debit, "credit": credit, **extra}
        db.execute(f"INSERT INTO acc.journal_lines ({', '.join(data)}) VALUES ({', '.join(['%s'] * len(data))})",
                   list(data.values()))
    if post:
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])
    return eid


@pytest.fixture
def team(env):
    db, acc, service = env["db"], env["acc"], SalesEngineerService(env["db"])

    def add(name, amount, side):
        return service.save_engineer(None, {"name_ar": name, "phone": "", "address": "", "opening_amount": amount,
                                            "opening_side": side, "opening_date": JAN})

    his, other = add(NAME, "1000", "cr"), add(OTHER, "400", "dr")
    due, cost = (one(db, "SELECT account_id FROM acc.default_accounts WHERE key = %s", k)
                 for k in ("eng_payable", "eng_commission"))
    him = {"engineer_id": his}
    e = {"DUE": move(db, "2026-11-10", "استحقاق نسبة", [(cost, 300, 0, {"cost_center_id": env["cc_a"]}), (due, 0, 300, him)]),
         "CASH": move(db, "2026-12-05", "سداد نقدي", [(due, 200, 0, him), (acc["110101"], 0, 200, {})]),
         "BANK": move(db, "2026-12-06", "سداد بنكي", [(due, 100, 0, him), (acc["110201"], 0, 100, {})]),
         "DRAFT": move(db, "2026-12-07", "سداد مسودة", [(due, 50, 0, him), (acc["110101"], 0, 50, {})], post=False)}
    stop(db, his)
    stop(db, other)
    due_code = one(db, "SELECT code FROM acc.accounts WHERE id = %s", due)
    return {**env, "his": his, "other": other, "due": due, "due_code": due_code, "m": e}


def shown(rows, entry_id):
    """(الطرف، نوعه) في كل سطور القيد المعروضة."""
    return {(r["party"], r["party_kind_name"]) for r in rows if r.get("entry_id") == entry_id}


# ---- دفتر الأستاذ --------------------------------------------------------------------------
def test_ledger_names_the_engineer_on_every_line_of_his_entries(team):
    rows = lines_of(team["service"].statement(date_from=F, date_to=T))
    for key in ("DUE", "CASH", "BANK"):                              # سطره وسطر الخزنة / البنك / المصروف قصاده
        assert len([r for r in rows if r["entry_id"] == team["m"][key]]) == 2
        assert shown(rows, team["m"][key]) == {(NAME, KIND)}
    assert shown(rows, team["e"]["RV"]) == {("شركة النور للمقاولات", "عميل")}
    assert shown(rows, team["e"]["TRF"]) == {("", "")}


def test_ledger_filters_by_engineer_with_his_opening_balance(team):
    ledger = team["service"].statement
    res = ledger(date_from=F, date_to=T, party_kind="engineer", party_id=team["his"])
    assert groups(res) == {team["due_code"]: (-1000, -1000)}
    assert [(r["debit"], r["credit"], r["balance"]) for r in lines_of(res)] == [
        (0, 300, -1300), (200, 0, -1100), (100, 0, -1000)]
    drafts = ledger(date_from=F, date_to=T, party_kind="engineer", party_id=team["his"], include_drafts=True)
    assert drafts["end"] == -950 and len(lines_of(drafts)) == 4
    assert ledger(date_from=F, date_to=T, party_kind="engineer", party_id=team["other"])["end"] == 400


def test_ledger_search_finds_the_engineer_name(team):
    rows = lines_of(team["service"].statement(date_from=F, date_to=T, search="طارق"))
    assert {r["entry_id"] for r in rows} == {team["m"][k] for k in ("DUE", "CASH", "BANK")} and len(rows) == 6


# ---- الرصيد واحد في كل مكان -----------------------------------------------------------------
def test_same_balance_in_the_engineers_screen_ledger_and_statement(team):
    db = team["db"]
    left = {r["id"]: r["left"] for r in SalesEngineerService(db).repository.list_balances()}
    assert left == {team["his"]: 1000, team["other"]: -400}
    for engineer_id, amount in left.items():
        assert StatementService(db).statement("engineer", engineer_id, JAN, T)["end"] == -amount      # (الدائن بالسالب)
        assert team["service"].statement(date_from=JAN, date_to=T, party_kind="engineer", party_id=engineer_id)["end"] == -amount
    assert StatementService(db).statement("account", team["due"], JAN, T)["end"] == -sum(left.values())


def test_account_statement_of_an_engineer(team):
    service = StatementService(team["db"])
    res = service.statement("engineer", team["his"], F, T)
    assert (res["prev"], res["debit"], res["credit"], res["end"]) == (-1000, 300, 300, -1000)
    assert [r["entry_id"] for r in lines_of(res)] == [team["m"][k] for k in ("DUE", "CASH", "BANK")]
    assert [(r["code"], r["name"], r["is_active"]) for r in service.parties("engineer")] == [
        ("ENG-001", NAME, False), ("ENG-002", OTHER, False)]
    assert service.first_party("engineer")["id"] == team["his"]


# ---- الخزينة والبنك ---------------------------------------------------------------------------
@pytest.mark.parametrize("service, entry", [(TreasuryStatementService, "CASH"), (BankStatementService, "BANK")])
def test_cash_statements_name_the_engineer_and_search_by_him(team, service, entry):
    statement = service(team["db"]).statement
    every = statement(None, F, T)
    assert shown(every["rows"], team["m"][entry]) == {(NAME, KIND)}
    found = statement(None, F, T, search="طارق")
    assert [r["entry_id"] for r in lines_of(found)] == [team["m"][entry]]
    assert (found["end"], found["debit"], found["credit"]) == (every["end"], every["debit"], every["credit"])


# ---- الصلاحيات --------------------------------------------------------------------------------
def test_names_need_the_report_permission(team):
    db, user = team["db"], {"id": SESSION.user_id, "username": "clerk", "is_admin": False, "full_access": False}
    calls = {"rep.general_ledger.view": lambda: team["service"].parties("engineer"),
             "acc.account_statement.view": lambda: StatementService(db).parties("engineer")}
    for allowed, names in calls.items():
        SESSION.start(user, set(calls) - {allowed} | {"sales.sales_engineers.view"})
        with pytest.raises(PermissionDenied):
            names()
        SESSION.start(user, {allowed})
        assert [r["name"] for r in names()] == [NAME, OTHER]


# ---- الشاشات والطباعة والإكسل -------------------------------------------------------------------
def pick(combo, kind):
    combo.setCurrentIndex(combo.findData(kind))


def excel(screen, path, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    screen.export_excel()
    return [[c for c in row if c is not None] for row in load_workbook(path).active.iter_rows(values_only=True)]


def test_ledger_screen_print_and_excel(team, monkeypatch, tmp_path):
    CompanyService(team["db"]).seed_logo()
    asked, real = [], team["service"].parties
    monkeypatch.setattr(team["service"], "parties", lambda kind, party_id=None: asked.append(party_id) or real(kind, party_id))
    screen = make_screen(team)
    try:
        set_period(screen)
        screen.set_column_visible("party", True)
        pick(screen.party_kind_combo, "engineer")
        assert screen.party_kind_combo.currentText() == KIND and "كل مهندسين المبيعات" in screen.party_edit.text()
        assert asked == []                                                # الأسماء وقت البحث بس
        screen.party_edit.set_value(team["his"])
        assert screen.party_edit.text() == f"ENG-001 — {NAME} (موقوف)" and asked == [team["his"]]
        assert "(موقوف)" in screen.title_label.text() and screen.result["end"] == -1000
        screen.refresh_screen()
        assert screen.filters()["party_id"] == team["his"]
        assert any(NAME in str(c) for row in excel(screen, tmp_path / "gl.xlsx", monkeypatch) for c in row)
        assert any("ENG-001" in d and "(موقوف)" in d and KIND in d for d in screen._make_print_request().options["dimensions"])
        pages = []
        intercept_statement_preview(monkeypatch, lambda d: pages.append(d.document.getAllText(0).text()))
        screen.print_button.click()
        assert pages and "1,100.00" in pages[0] and f"{NAME} (موقوف)" in pages[0], pages
    finally:
        screen.close()
        screen.deleteLater()


def test_account_statement_screen_and_excel(team, monkeypatch, tmp_path):
    from app.ui.screens.account_statement_screen import AccountStatementScreen

    screen = AccountStatementScreen(StatementService(team["db"]), opener=lambda _key: None)
    try:
        set_period(screen)
        pick(screen.kind_combo, "engineer")
        assert KIND in screen.kind_combo.currentText() and not screen.target_find.isHidden()
        assert screen.target_edit.text() == f"ENG-001 — {NAME} (موقوف)"
        assert screen.result["end"] == -1000 and NAME in screen.title_label.text()
        screen.target_edit.set_value(team["other"])
        assert screen.result["end"] == 400 and OTHER in screen.title_label.text()
        rows = excel(screen, tmp_path / "statement.xlsx", monkeypatch)
        assert any("400.00 مدين" in str(c) for row in rows for c in row) and not [s for s in team["shown"] if "تعذّر" in s]
    finally:
        screen.close()
        screen.deleteLater()


def test_treasury_screen_print_and_excel(team, monkeypatch, tmp_path):
    from app.ui.screens.treasury_statement_screen import TreasuryStatementScreen

    CompanyService(team["db"]).seed_logo()
    screen = TreasuryStatementScreen(TreasuryStatementService(team["db"]), opener=lambda _key: None)
    try:
        set_period(screen)
        column = [k for k, _t in screen.COLUMNS].index("party")
        row = next(r for r, data in enumerate(screen.table.rows) if data.get("entry_id") == team["m"]["CASH"])
        assert (screen.table.item(row, column).text(), screen.table.item(row, column).toolTip()) == (NAME, KIND)
        assert any(NAME in str(c) for line in excel(screen, tmp_path / "cash.xlsx", monkeypatch) for c in line)
        parties = []
        from app.printing import cash_statement
        draw = cash_statement.wrap
        monkeypatch.setattr(cash_statement, "wrap", lambda value, *a, **k: parties.append(value) or draw(value, *a, **k))
        intercept_statement_preview(monkeypatch, lambda d: None)
        screen.print_button.click()
        assert NAME in parties, team["shown"]
    finally:
        screen.close()
        screen.deleteLater()
