"""مطابقة الرقابة على مستندات اختبار فعلية وحالات نقص الربط."""
import csv
import datetime as dt
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.security.session import SESSION
from app.services import navigation_service as nav
from app.services.control_reconciliation_service import ControlReconciliationService
from app.services.customer_statement_service import CustomerStatementService
from app.services.errors import BusinessError, PermissionDenied
from app.services.stock_valuation_service import StockValuationService
from app.services.supplier_statement_service import SupplierStatementService
from app.services.treasury_statement_service import TreasuryStatementService
from app.services.voucher_service import VoucherService
from tests.test_cost_differences import D0, D1, D2, D3, book_all, buy, env, qapp, sell
from tests.helpers import check_custom_plans
from tests.test_income_statement import entry
from tests.test_stock_valuation import sample


def prepare(env):
    buy(env, 10, 100, D0)
    sell(env, 5, D2)
    buy(env, 10, 160, D1)
    db = env["db"]
    treasury = db.fetch_value("SELECT id FROM cash.treasuries WHERE code = 'TRS-001'")
    VoucherService("receipt", db).save_draft(None, dict(voucher_date=D2, party_id=env["cust"],
        source_kind="treasury", treasury_id=treasury, amount="1200", description="تحصيل"), post=True)
    return treasury


def test_real_statements_inventory_gap_and_correction(env):
    db = env["db"]
    treasury = prepare(env)
    entry(db, D2, "مسودة", [("110101", 123, 0), ("4101", 0, 123)], post=False)
    svc = ControlReconciliationService(db)
    assert not svc.report(D0-dt.timedelta(days=1))["rows"]
    assert svc.report(D1)["count"] == 2
    result = svc.report(D2)
    assert (result["matched"], result["issues"], result["absolute"]) == (3, 1, 150)
    rows = {r["kind"]: r for r in result["rows"]}
    for group, service, holder in (("customers", CustomerStatementService, env["cust"]),
                                   ("suppliers", SupplierStatementService, env["sup"]),
                                   ("cash", TreasuryStatementService, treasury)):
        r = rows[group]
        assert r["ledger"] == r["detail"] == service(db).statement(holder, D2, D2)["end"]
        assert r["balances"][0]["balance"] == r["detail"]
    assert rows["customers"]["detail"] == -60 and rows["suppliers"]["ledger"] > 0
    assert rows["cash"]["detail"] == 1200
    assert (rows["inventory"]["detail"], rows["inventory"]["ledger"], result["negative"]) == (1950, 2100, -150)
    assert "lines" not in rows["inventory"] and "movements" not in rows["customers"]      # الملخص من غير سطور
    stock = svc.details(D2, rows["inventory"])
    assert stock["movements"][-1]["running"] == -150
    assert stock["movements"][-1]["description"].startswith("INV-")
    reason = rows["inventory"]["note"]
    assert "أقل من حركة الأستاذ" in reason and "150.00" in reason and D2.strftime("%d/%m/%Y") in reason
    assert "INV-" not in reason
    assert svc.report(D2, keyword="1105", status="issues")["count"] == 1
    assert svc.report(D2, group="customers", status="gap")["rows"] == []
    book_all(env, D3)
    assert svc.report(D3)["matched"] == 4
    assert svc.report(D2)["gaps"] == 1


def test_stock_matches_company_valuation(env):
    sample(env)
    db = env["db"]
    reference = StockValuationService(db).report(D2)
    r = ControlReconciliationService(db).report(D2, group="inventory", details=True)["rows"][0]
    assert r["balances"] == reference["rows"]
    assert r["detail"] == reference["value"] == 985
    assert r["ledger"] == reference["accounts"] and r["movements"][-1]["running"] == r["gap"] == 0


def test_inventory_account_used_by_category_is_counted_once(env):
    db = env["db"]
    db.execute("INSERT INTO inv.item_categories (seq, name, inventory_account_id) "
               "VALUES ((SELECT coalesce(max(seq), 0)+1 FROM inv.item_categories), 'فئة تجريبية', "
               "(SELECT account_id FROM acc.default_accounts WHERE key='inventory'))")
    buy(env, 10, 100, D0)
    row = ControlReconciliationService(db).report(D0, group="inventory")["rows"][0]
    assert row["ledger"] == row["detail"] == 1000
    assert row["item"].count("1105") == 1


def test_unlinked_cash_account_and_zero_net(env):
    db = env["db"]
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, "
               "classification, cash_flow, role_code) VALUES ('110104', 'غير مربوطة', "
               "(SELECT id FROM acc.accounts WHERE code='1101'), true, 'asset', 'dr', 'current', 'cash', 'cash')")
    entry(db, D0, "حركة أولى", [("110104", 750, 0), ("4101", 0, 750)])
    entry(db, D1, "حركة عكسية", [("110104", 0, 750), ("4101", 750, 0)])
    svc = ControlReconciliationService(db)
    first = svc.report(D0)
    assert first["negative"] == -750
    assert "الحساب غير مربوط بخزينة" in first["rows"][0]["note"]
    assert svc.details(D0, first["rows"][0])["lines"][0]["entry_no"] in first["rows"][0]["note"]
    r = svc.report(D1, group="cash", status="review")
    assert r["warnings"] == 1 and r["matched"] == r["absolute"] == 0
    assert r["rows"][0]["missing"] == 2
    assert "غير مربوط بخزينة" in r["rows"][0]["note"] and "الصافي صفر" in r["rows"][0]["note"]


def test_missing_parties_opposite_differences(env, monkeypatch):
    svc = ControlReconciliationService(env["db"])
    controls = [dict(id=i, code=str(i), kind=k, name=k) for i, k in enumerate(("customers", "suppliers"))]
    def snapshot(day, groups, account_id=None):
        return controls, [dict(account_id=i, customers=None, suppliers=None, debit=Decimal("100.25"),
                               credit=Decimal(0)) for i in range(2)], None
    monkeypatch.setattr(svc.repository, "snapshot", snapshot)
    SESSION.start({"id": 1}, {svc.PERM + ".view"})
    r = svc.report(D0, details=True)
    assert r["absolute"] == Decimal("200.50") and r["gaps"] == 2
    assert r["positive"] == -r["negative"] == Decimal("100.25")
    assert "سطر مدين بلا عميل" in r["rows"][0]["note"]
    assert "سطر مدين بلا مورد" in r["rows"][1]["note"]


def test_link_warning_explains_zero_net_and_identifies_unlinked_entry():
    from app.services.control_reconciliation_service import linked_account

    lines = [dict(entry_no=ref, suppliers=holder, amount=Decimal(amount))
             for ref, holder, amount in (("JV-100", "المورد", 45), ("JV-101", None, 900), ("JV-102", None, -900))]
    row = linked_account(dict(kind="suppliers", code="21", name="الموردون"), lines)
    assert row["state"] == "review" and row["gap"] == 0 and row["detail"] == 45
    assert "بلا مورد" in row["note"] and "JV-101" in row["note"] and "JV-102" in row["note"]
    assert "JV-100" not in row["note"]
    assert "تساوى المدين والدائن" in row["note"]


def test_inventory_note_distinguishes_unpaired_days_and_valuation(monkeypatch):
    from app.services.control_reconciliation_service import inventory

    monkeypatch.setattr(StockValuationService, "calculate", lambda scope, data: dict(value=data, rows=[]))
    def reason(daily, ledger, value):
        stock = dict(scope={"date_to": D2}, daily=daily, valuation=Decimal(value))
        return inventory([], ledger, stock)["note"]

    movement = dict(entry_date=D0, documents="DOC-01", detail=Decimal(100))
    posting = dict(entry_date=D0, amount=Decimal(100))
    assert "بلا قيد أستاذ" in reason([movement], [], 100)
    assert "بلا حركة مخزون" in reason([], [posting], 0)
    assert "التقييم مطابق" == reason([movement], [posting], 100)
    note = reason([movement], [posting], 120)
    assert "متوسط التكلفة أعلى" in note and "20.00" in note and "بلا قيد" not in note
    note = reason([movement], [dict(posting, entry_date=D1, amount=90)], 105)
    assert "عدد أيام الاختلاف 2" in note and "10.00" in note and "5.00" in note and "DOC-01" not in note


def test_access_menu_and_stock_scope(env, monkeypatch):
    from app.ui.screen_registry import SCREEN_FACTORIES
    svc = ControlReconciliationService(env["db"])
    buy(env, 3, 50, D0)
    key = "control_reconciliation"
    assert key in SCREEN_FACTORIES
    SESSION.start({"id": 1}, {svc.PERM + ".export", svc.SHOW_COST})
    assert not nav.find_item(nav.menu_tree(SESSION.can), key)
    with pytest.raises(PermissionDenied):
        svc.report(D1)
    SESSION.reload_permissions({svc.PERM + ".view"})
    assert nav.find_item(nav.menu_tree(SESSION.can), key)["title"] == "مطابقة حسابات الرقابة"
    assert "inventory" not in svc.groups()
    with pytest.raises(PermissionDenied):
        svc.report(D1, group="inventory")
    with pytest.raises(PermissionDenied):
        svc.require_access(export=True)
    with pytest.raises(BusinessError):
        svc.report(D1, group="unknown")
    from app.repositories.stock_valuation_repository import StockValuationRepository
    monkeypatch.setattr(StockValuationRepository, "valuation_in", lambda *a, **kw: pytest.fail("stock access"))
    assert [r["kind"] for r in svc.report(D1)["rows"]] == ["suppliers"]

def test_screen_details_pages_filters_and_export(remote_reader, env, qapp, monkeypatch, tmp_path):
    from app.ui.screens import control_reconciliation_screen as ui

    prepare(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    svc = ControlReconciliationService(env["db"])
    revoke = remote_reader(svc.PERM + ".view", svc.PERM + ".export", svc.SHOW_COST)
    s = ui.ControlReconciliationScreen(svc, today=D2)
    s.setAttribute(ui.Qt.WA_DontShowOnScreen)
    s.resize(1024, 620)
    s.show()
    qapp.processEvents()
    try:
        assert not env["shown"] and s.result["count"] == 4
        assert s.table.rowCount() == 3 and s.cards["absolute"].text() == "150.00"
        s.next_button.click()
        assert s.page == 2 and s.table.rows[0]["kind"] == "inventory"
        note = s.table.rows[0]["note"]
        assert "أقل من حركة الأستاذ" in note and s.table.item(0, s.column_keys().index("note")).text() == note
        assert s.table.wordWrap()
        seen = []

        def inspect(dialog):
            assert any(note in label.text() for label in dialog.findChildren(ui.QLabel))
            tabs = dialog.findChild(ui.QTabWidget)
            assert tabs.count() == 3
            moves = tabs.widget(0)
            assert len(moves.records) == 3 and moves.next.isEnabled()
            moves.next.click()
            assert moves.table.rows[0]["running"] == -150
            moves.only.click()
            assert moves.page == 1 and moves.table.rows[0]["change"] == -150
            assert tabs.widget(1).records[0]["value"] == 1950
            assert sum(l["amount"] for l in tabs.widget(2).records) == 2100
            seen.append(True)

        monkeypatch.setattr(ui.QDialog, "exec", inspect)
        s._details(0, s.column_keys().index("gap"))
        assert seen
        s.set_column_visible("side", False)
        path = tmp_path / "check.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_button.click()
        assert path.exists(), env["shown"]
        book = load_workbook(path)
        assert book.active["C1"].value == "التفصيلي"
        assert book.active["E6"].value == 150 and book.active["E4"].value == -150
        assert book.active["G4"].value == note and book.active["G4"].alignment.wrap_text
        assert book["تقييم المخزون"]["H2"].value == 1950
        assert book["حركة الفرق اليومية"]["G4"].value == -150
        book.close()
        s.status_combo.setCurrentIndex(s.status_combo.findData("issues"))
        assert s.result["count"] == 1
        path = tmp_path / "check.csv"
        s.export_button.click()
        with path.open(encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        assert len(rows) == 2 and "1105" in rows[1][1] and Decimal(rows[1][5]) == -150
        assert rows[1][-1] == note
        s.group_combo.setCurrentIndex(s.group_combo.findData("customers"))
        assert not s.table.rows and not s.export_button.isEnabled()
        s.reset()
        s.query.setText("1105")
        assert not s.export_button.isEnabled()
        s.run()
        assert s.result["count"] == 1
        s.date_edit.setDate(ui._qdate(D1))
        assert s.result["matched"] == 1
        s.reset()
        revoke(svc.SHOW_COST)
        s._details(0, 0)
        assert not s.result and not s.table.rows
        s.refresh_screen()
        assert s.group_combo.findData("inventory") == -1
        assert s.result["count"] == 3 and s.result["absolute"] == 0
        path = tmp_path / "without_cost.xlsx"
        s.export_button.click()
        book = load_workbook(path)
        assert "تقييم المخزون" not in book.sheetnames and "حركة الفرق اليومية" not in book.sheetnames
        book.close()
        revoke(svc.PERM + ".export")
        s.refresh_list()
        assert not s.export_button.isEnabled()
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def unguarded_entry(db, *args, **kw):
    """القاعدة بترفض سطر رقابة من غير طرف، فالحارس بيتقفل في القاعدة المؤقتة وقت الإدخال بس (بيانات قديمة أو منقولة)."""
    db.execute("ALTER TABLE acc.journal_lines DISABLE TRIGGER USER")
    try:
        return entry(db, *args, **kw)
    finally:
        db.execute("ALTER TABLE acc.journal_lines ENABLE TRIGGER USER")


def with_differences(env):
    """فرق مخزون · خزينة من غير ربط · سطور عملاء وموردين من غير طرف (واحد · اتنين صافي صفر · أكتر) · مسودة."""
    db = env["db"]
    prepare(env)
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, "
               "classification, cash_flow, role_code) VALUES ('110104', 'غير مربوطة', "
               "(SELECT id FROM acc.accounts WHERE code='1101'), true, 'asset', 'dr', 'current', 'cash', 'cash')")
    entry(db, D0, "حركة أولى", [("110104", 750, 0), ("4101", 0, 750)])
    entry(db, D1, "حركة عكسية", [("110104", 0, 750), ("4101", 750, 0)])
    unguarded_entry(db, D0, "عميل واحد", [("1103", 100, 0), ("4101", 0, 100)])
    unguarded_entry(db, D1, "عميل عكسي", [("1103", 0, 100), ("4101", 100, 0)])
    unguarded_entry(db, D3, "عميل تالت", [("1103", 12.34, 0), ("1103", 0, 2), ("4101", 0, 10.34)])
    unguarded_entry(db, D0, "مورد دائن", [("2101", 0, 40), ("4101", 40, 0)])
    unguarded_entry(db, D2, "مورد مسودة", [("2101", 0, 9), ("4101", 9, 0)], post=False)
    entry(db, D3, "مخزون من غير حركة", [("1105", 77, 0), ("4101", 0, 77)])
    buy(env, 3, 55, D3)


def test_summary_is_the_detailed_result_without_lines(env):
    """الملخص المتجمّع في القاعدة = الحساب من السطور نفسها، في كل الحالات والفلاتر."""
    with_differences(env)
    svc = ControlReconciliationService(env["db"])
    states = set()
    for day in (D0-dt.timedelta(days=1), D0, D1, D2, D3):
        for group in (None, "customers", "suppliers", "inventory", "cash"):
            for status in (None, "issues", "ok", "gap", "review"):
                short = svc.report(day, group=group, status=status)
                full = svc.report(day, group=group, status=status, details=True)
                assert short["count"] == full["count"] and full["count"] == len(full["rows"])
                for a, b in zip(short["rows"], full["rows"]):
                    assert "account_id" in a and "lines" not in a and "movements" not in a
                    assert {k: repr(v) for k, v in a.items() if k != "account_id"} == {
                        k: repr(v) for k, v in b.items() if k not in ("lines", "movements")}
                    assert repr(svc.details(day, a)) == repr(b)
                    states.add((a["kind"], a["state"], a["missing"]))
                assert {k: repr(v) for k, v in short.items() if k != "rows"} == {
                    k: repr(v) for k, v in full.items() if k != "rows"}
    assert {("customers", "gap", 1), ("customers", "review", 2), ("customers", "gap", 4), ("suppliers", "gap", 1),
            ("cash", "gap", 1), ("cash", "review", 2), ("inventory", "gap", 0), ("cash", "ok", 0)} <= states
    notes = {r["item"][:4]: r["note"] for r in svc.report(D3)["rows"]}
    assert "سطور بلا عميل (عددها 4)" in notes["1103"] and "سطر دائن بلا مورد" in notes["2101"]
    assert svc.details(D0-dt.timedelta(days=1), svc.report(D0)["rows"][0]) is None


def test_opening_reads_totals_only_and_details_one_account(env, qapp, monkeypatch):
    """الفتح والطباعة من غير سحب سطور الأستاذ، والتفاصيل بتسحب سطور الحساب اللي اتضغط عليه بس."""
    from app.repositories.control_reconciliation_repository import ControlReconciliationRepository as Repo
    from app.ui.screens import control_reconciliation_screen as ui

    with_differences(env)
    asked = []
    real = Repo.snapshot
    monkeypatch.setattr(Repo, "snapshot", lambda self, day, groups, account_id=None: (
        asked.append((list(groups), account_id)), real(self, day, groups, account_id))[1])
    svc = ControlReconciliationService(env["db"])
    s = ui.ControlReconciliationScreen(svc, today=D3)
    try:
        assert s.result["count"] == 5 and not asked and not env["shown"]
        check_custom_plans(env["db"], s.run)
        assert not asked
        seen = []
        monkeypatch.setattr(ui.QDialog, "exec", lambda dialog: seen.append(
            [len(t.records) for t in dialog.findChild(ui.QTabWidget).findChildren(ui.DetailPage)]))
        index = next(i for i, r in enumerate(s.table.rows) if r["kind"] == "customers")
        account = s.table.rows[index]["account_id"]
        s._details(index, 0)
        assert asked == [(["customers"], account)] and seen and seen[0][0] == seen[0][2] > 4
        lines = env["db"].fetch_value("SELECT count(*) FROM acc.journal_lines l JOIN acc.journal_entries e "
                                      "ON e.id = l.entry_id AND e.status = 'posted' WHERE l.account_id = %s", [account])
        assert seen[0][0] == lines
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_average_cost_is_the_last_movement_of_each_kind(env):
    """متوسط التكلفة من آخر حركة حقيقية لكل (صنف + نوع) لحد اليوم — نفس نتيجة المرور على كل الحركات."""
    from app.repositories.stock_count_repository import StockCountRepository

    sample(env)
    db = env["db"]
    buy(env, 4, 70, D3)
    items = [r["id"] for r in db.fetch_all("SELECT id FROM inv.items")]
    assert db.fetch_value("SELECT count(DISTINCT (item_id, stock_kind)) FROM inv.stock_movements") > 1
    for day in (D0-dt.timedelta(days=1), D0, D1, D2, D3):
        for ids in (items, items[:1], items[::-1] + items, [10**6]):
            expected = db.fetch_all(
                "SELECT DISTINCT ON (item_id, stock_kind) item_id, stock_kind, avg_cost_after FROM inv.stock_movements "
                "WHERE item_id = ANY(%s) AND NOT is_virtual AND movement_date <= %s "
                "ORDER BY item_id, stock_kind, movement_date DESC, day_seq DESC, id DESC", [ids, day])
            assert StockCountRepository(db).average_costs(ids, day) == {
                (r["item_id"], r["stock_kind"]): Decimal(r["avg_cost_after"] or 0) for r in expected}


@pytest.mark.parametrize("ext,stock", [("csv", False), ("xlsx", False), ("xlsx", True)])
def test_sec01_custom_writer(env, remote_reader, monkeypatch, tmp_path, ext, stock):
    from app.ui.screens import control_reconciliation_screen as ui

    prepare(env)
    svc = ControlReconciliationService(env["db"])
    revoke = remote_reader(svc.PERM + ".view", svc.PERM + ".export", svc.SHOW_COST)
    screen = ui.ControlReconciliationScreen(svc, today=D2)
    if stock:
        assert screen.result["stock"]  # revoke after the current workbook is fully prepared
    path = tmp_path / ("control." + ext)
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    name = "write_csv" if ext == "csv" else "write_excel"
    writer = getattr(ui, name)
    calls = []

    def intercept(*args):
        writer(*args)
        calls.append(True)
        if stock:
            assert args[1]["stock"]
        revoke(svc.SHOW_COST if stock else svc.PERM + ".export")

    try:
        monkeypatch.setattr(ui, name, intercept)
        screen.export_excel()
        assert calls and not list(tmp_path.iterdir())
    finally:
        screen.deleteLater()


@pytest.mark.parametrize("action", ["page", "tab", "filter"])
def test_sec01_revoke_in_details(env, qapp, remote_reader, monkeypatch, action):
    from app.ui.screens import control_reconciliation_screen as ui

    prepare(env)
    svc = ControlReconciliationService(env["db"])
    revoke = remote_reader(svc.PERM + ".view", svc.SHOW_COST)
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    screen = ui.ControlReconciliationScreen(svc, today=D2)
    seen = []

    def inspect(dialog):
        tabs = dialog.findChild(ui.QTabWidget)
        page = tabs.widget(0)
        assert page.table.rows and page.next.isEnabled()
        revoke(svc.SHOW_COST)
        if action == "tab":
            tabs.setCurrentIndex(1)
        elif action == "filter":
            page.only.click()
        else:
            page.next.click()
        assert all(not tabs.widget(i).records and not tabs.widget(i).table.rows for i in range(tabs.count()))
        seen.append(True)

    try:
        screen.next_button.click()
        monkeypatch.setattr(ui.QDialog, "exec", inspect)
        screen._details(0, screen.column_keys().index("gap"))
        assert seen and screen.result is None
    finally:
        screen.deleteLater()


@pytest.mark.parametrize("single", [True, False])
def test_bug02_opposite_entries_keep_viewed_lines_until_refresh(env, qapp, monkeypatch, tmp_path, single):
    from app.database.db import Database
    from app.ui.screens import control_reconciliation_screen as ui

    prepare(env)
    service = ControlReconciliationService(env["db"])
    screen = ui.ControlReconciliationScreen(service, today=D2)
    other = Database(env["db"].settings)
    path = tmp_path / "viewed.xlsx"
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    seen = []
    monkeypatch.setattr(ui.QDialog, "exec", lambda dlg: seen.append(
        len(dlg.findChild(ui.QTabWidget).widget(2).records)))
    prompts = []
    monkeypatch.setattr(ui.messages, "ask_yes_no", lambda *a: prompts.append(a[-1]) or False)

    def inspect():
        index = next(i for i, row in enumerate(screen.table.rows) if row.get("kind") == "inventory")
        screen._details(index, 0)

    try:
        if single:
            screen.group_combo.setCurrentIndex(screen.group_combo.findData("inventory"))
        inspect()
        assert seen == [3]
        entry(other, D2, "إضافة", [("1105", 123, 0), ("4101", 0, 123)])
        entry(other, D2, "عكس", [("4101", 123, 0), ("1105", 0, 123)])
        assert service.report(**screen.filters()) == screen.result
        inspect()
        assert seen == [3, 3]
        path.write_bytes(b"prior")
        screen.export_excel()
        if not single:
            assert prompts and path.read_bytes() == b"prior"
            monkeypatch.setattr(ui.messages, "ask_yes_no", lambda *a: True)
            screen.export_excel()
        else:
            assert not prompts
        book = load_workbook(path)
        assert book["سطور الأستاذ"].max_row == 4
        assert "تفاصيل محفوظة" in str(list(book.active.values))
        book.close()
        screen.run()
        inspect()
        assert seen == [3, 3, 5]
        screen.export_excel()
        book = load_workbook(path)
        assert book["سطور الأستاذ"].max_row >= 6
        book.close()
    finally:
        other.close()
        screen.deleteLater()
