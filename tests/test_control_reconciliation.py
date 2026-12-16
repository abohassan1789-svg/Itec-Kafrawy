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
    assert rows["inventory"]["movements"][-1]["running"] == -150
    assert rows["inventory"]["movements"][-1]["description"].startswith("INV-")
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
    r = ControlReconciliationService(db).report(D2, group="inventory")["rows"][0]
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
    assert first["rows"][0]["lines"][0]["entry_no"] in first["rows"][0]["note"]
    r = svc.report(D1, group="cash", status="review")
    assert r["warnings"] == 1 and r["matched"] == r["absolute"] == 0
    assert r["rows"][0]["missing"] == 2
    assert "غير مربوط بخزينة" in r["rows"][0]["note"] and "الصافي صفر" in r["rows"][0]["note"]


def test_missing_parties_opposite_differences(env, monkeypatch):
    svc = ControlReconciliationService(env["db"])
    controls = [dict(id=i, code=str(i), kind=k, name=k) for i, k in enumerate(("customers", "suppliers"))]
    def snapshot(day, groups):
        return controls, [dict(account_id=i, customers=None, suppliers=None, debit=Decimal("100.25"),
                               credit=Decimal(0)) for i in range(2)], None
    monkeypatch.setattr(svc.repository, "snapshot", snapshot)
    SESSION.start({"id": 1}, {svc.PERM + ".view"})
    r = svc.report(D0)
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

def test_screen_details_pages_filters_and_export(env, qapp, monkeypatch, tmp_path):
    from app.ui.screens import control_reconciliation_screen as ui

    prepare(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    s = ui.ControlReconciliationScreen(ControlReconciliationService(env["db"]), today=D2)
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
        SESSION.start({"id": 1}, {s.service.PERM + ".view", s.service.PERM + ".export"})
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
        SESSION.reload_permissions({s.service.PERM + ".view"})
        s.refresh_list()
        assert not s.export_button.isEnabled()
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()
