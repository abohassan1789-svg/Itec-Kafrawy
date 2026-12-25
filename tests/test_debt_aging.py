"""أعمار الديون على مستندات الاختبار الفعلية، من غير اتصال بقاعدة التشغيل."""
import csv
import datetime as dt
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.security.session import SESSION
from app.services import navigation_service as nav
from app.services.debt_aging_service import BANDS, DebtAgingService
from app.services.errors import BusinessError, PermissionDenied
from tests.test_customer_receipt_allocations import D1, D2, D3, env, qapp, receipt, sell
from tests.test_supplier_payment_allocations import buy, env as supplier_env, pay


def test_age_boundaries_and_basis(env):
    service = DebtAgingService(env["db"])
    end = D1 + dt.timedelta(days=91)
    for age in (-1, 0, 30, 31, 60, 61, 90, 91):
        sell(env, [(env["item"], "1", "100")], due=end-dt.timedelta(days=age))
    r = service.report(end, "EGP")
    assert [r[k] for k in BANDS] == [114, 228, 228, 228, 114]
    assert r["count"] == 8 and r["due"] == 798 and r["value"] == 912
    assert len(r["rows"]) == 1 and r["rows"][0]["value"] == 912
    for k in BANDS:
        assert service.report(end, "EGP", band=k)["value"] == r[k]
    issued = service.report(end, "EGP", basis="invoice_date")
    assert issued["older"] == 912 and issued["not_due"] == 114 and issued["future"] == 0
    with pytest.raises(BusinessError):
        service.report(end, "EGP", basis="invoice_date", band="future")


@pytest.mark.parametrize("party,fixture", [("customer", "env"), ("supplier", "supplier_env")])
def test_documents_by_date(request, party, fixture):
    data = request.getfixturevalue(fixture)
    service = DebtAgingService(data["db"])
    issue, voucher, payload, holder = ((sell, data["rv"], receipt, "cust") if party == "customer"
                                      else (buy, data["pv"], pay, "sup"))
    lines = [(data["item"], "10", "100"), (data["item2"], "2", "50")]
    issue(data, lines, post=False)
    issue(data, lines, pay_kind="cash", source_kind="treasury", treasury_id=data["egp_box"])
    iid, items = issue(data, lines)
    data["ret"].save_draft(None, {"return_date": D2, party+"_id": data[holder], "warehouse_id": data["main"],
                                 "currency_code": "EGP", "lines": [{"source_line_id": items[0]["id"], "qty": "2"}]},
                           post=True)
    voucher.save_draft(None, payload(data, "150", [(iid, "100.25")]), post=True)
    voucher.save_draft(None, payload(data, "50", [(iid, "50")]), post=True)
    voucher.save_draft(None, payload(data, "100", [(iid, "100")]))

    def report(day):
        return service.report(day, "EGP", party)

    assert not report(D1-dt.timedelta(days=1))["rows"]
    assert report(D1)["value"] == 1254
    assert report(D2)["value"] == 1026
    r = report(D3)
    assert r["count"] == 1 and r["paid"] == Decimal("150.25") and r["returned"] == 228
    moves = r["invoices"][0]["movements"]
    assert [m["day"] for m in moves] == [D2, D3, D3]
    assert [m["amount"] for m in moves] == [228, Decimal("100.25"), 50]
    assert len(report(D2)["invoices"][0]["movements"]) == 1
    assert r["value"] == Decimal("875.75") == voucher.open_invoices(data[holder], "EGP")[0]["remaining_amount"]
    assert service.report(D3, "EGP", party, keyword=r["invoices"][0]["invoice_no"])["count"] == 1
    vid = voucher.save_draft(None, payload(data, "875.75", [(iid, "875.75")]), post=True)
    assert not report(D3)["rows"] and report(D2)["value"] == 1026
    voucher.unpost(vid)
    assert report(D3)["value"] == r["value"]


def test_separate_currencies(env):
    svc = DebtAgingService(env["db"])
    assert svc.choices()[0] == "EGP" and "USD" in svc.choices()
    cust = env["usd_cust"]
    lines = [{"item_id": env["item"], "qty": "2", "unit_price": "100", "tax_code_id": env["vat0"],
              "currency_code": "USD", "fx_rate": "50"},
             {"item_id": env["item2"], "qty": "1", "unit_price": "300", "tax_code_id": env["vat0"],
              "currency_code": "EGP", "fx_rate": "1"}]
    iid, _ = sell(env, lines, cust=cust, currency_mode="multi")
    env["rv"].save_draft(None, receipt(env, "300", [(iid, "300")], cust=cust), post=True)
    assert svc.report(D2, "EGP")["value"] == 300
    assert svc.report(D3, "EGP")["value"] == 0
    assert svc.report(D3, "USD", keyword="gulf")["value"] == 200


def test_gross_is_the_sum_of_the_currency_lines_in_every_invoice_shape(env):
    """إجمالي الفاتورة في التقرير = مجموع سطورها بعملة التقرير، سواء اتاخد من رأس الفاتورة أو من السطور."""
    from tests.helpers import check_custom_plans

    db, svc = env["db"], DebtAgingService(env["db"])
    usd = {"cust": env["usd_cust"]}
    mixed = [dict(item_id=env["item"], qty="3", unit_price="33.33", tax_code_id=env["vat0"], currency_code=c, fx_rate=r)
             for c, r in (("USD", "50"), ("EGP", "1"), ("USD", "50"))]
    made = [sell(env, [(env["item"], "3", "33.33"), (env["item2"], "7", "0.99")])[0],
            sell(env, [(env["item"], "2", "19.95")], discount_amount="7.35", prices_include_vat=True)[0],
            sell(env, mixed, currency_mode="multi", **usd)[0],
            sell(env, [(env["item2"], "5", "12.49")], currency_code="USD", fx_rate="48.5", **usd)[0]]
    sell(env, [(env["item"], "1", "10")], post=False)
    sell(env, [(env["item"], "1", "10")], pay_kind="cash", source_kind="treasury", treasury_id=env["egp_box"])
    seen = set()
    for currency in ("EGP", "USD"):
        expected = {r["invoice_id"]: r["gross"] for r in db.fetch_all(
            "SELECT invoice_id, sum(total_amount) AS gross FROM sales.sales_invoice_lines "
            "WHERE invoice_id = ANY(%s) AND currency_code = %s GROUP BY 1", [made, currency])}
        bills = svc.report(D3, currency)["invoices"]
        assert {b["id"]: repr(b["gross"]) for b in bills} == {k: repr(v) for k, v in expected.items()}
        assert all(b["movements"] == [] for b in bills)
        seen |= {(currency, b["id"]) for b in bills}
    assert seen == {("EGP", made[0]), ("EGP", made[1]), ("EGP", made[2]), ("USD", made[2]), ("USD", made[3])}
    check_custom_plans(db, lambda: svc.report(D3, "EGP"))


def test_permissions_and_menu(env):
    from app.ui.screen_registry import SCREEN_FACTORIES
    svc = DebtAgingService(env["db"])
    assert "debt_aging" in SCREEN_FACTORIES
    SESSION.start({"id": 1}, {"rep.customer_statement.view", svc.PERM + ".export"})
    assert not nav.find_item(nav.menu_tree(SESSION.can), "debt_aging")
    with pytest.raises(PermissionDenied):
        svc.report(D3, "EGP")
    with pytest.raises(PermissionDenied):
        svc.choices()
    SESSION.reload_permissions({svc.PERM + ".view"})
    svc.require_access()                                      # الصلاحية شغالة، والتقرير مخفي من القائمة (المستخدم 2026-12-25)
    assert nav.menu_tree(SESSION.can) == []
    with pytest.raises(PermissionDenied):
        svc.require_access(export=True)

def test_table_details_filters_and_exports(env, qapp, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from app.ui.screens import debt_aging_screen as screen

    end = D1 + dt.timedelta(days=91)
    for age, cust in ((91, "cust"), (30, "cust"), (0, "cust2"), (-1, "cust2")):
        sell(env, [(env["item"], "1", "100")], cust=env[cust], due=end-dt.timedelta(days=age))
    monkeypatch.setattr(screen, "PAGE_SIZE", 1)
    s = screen.DebtAgingScreen(DebtAgingService(env["db"]), today=end)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    s.resize(1150, 680)
    s.show()
    qapp.processEvents()
    try:
        assert not env["shown"] and s.cards["value"].text() == "456.00"
        assert s.table.rowCount() == 2 and s.table.rows[-1]["count"] == 4
        seen = []

        def inspect(dialog):
            table = dialog.findChild(screen.DataTable)
            seen.append(table.rows)

        monkeypatch.setattr(screen.QDialog, "exec", inspect)
        s.table.cellClicked.emit(0, s.column_keys().index("d30"))
        assert len(seen[-1]) == 2 and seen[-1][-1]["value"] == 114
        s.next_button.click()
        assert s.page == 2 and s.table.rows[0]["id"] != seen[-1][0]["party_id"]
        s.table.cellClicked.emit(1, s.column_keys().index("value"))
        assert len(seen[-1]) == 5 and seen[-1][-1]["value"] == 456
        s.set_column_visible("code", True)
        s.set_column_visible("count", False)
        path = tmp_path / "aging.xlsx"
        monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_button.click()
        book = load_workbook(path)
        assert book.active["B1"].value == "الكود" and book.active["C1"].value == "لم يستحق"
        assert book.active["H4"].value == 456 and book["الفواتير"]["J6"].value == 456
        assert book["الفواتير"]["C2"].value.date() == D1
        book.close()
        path = tmp_path / "aging.csv"
        s.export_button.click()
        with path.open(encoding="utf-8-sig") as f:
            lines = list(csv.reader(f))
        assert len(lines) == 5 and sum(Decimal(line[-1]) for line in lines[1:]) == 456
        s.buttons["future"].click()
        assert s.result["count"] == 1
        s.basis_combo.setCurrentIndex(1)
        assert s.result["older"] == 456 and s.result["not_due"] == 114
        assert s.buttons["future"].isHidden() and s.table.isColumnHidden(s.column_keys().index("future"))
        s.query.setText("النيل")
        assert not s.export_button.isEnabled()
        s.run()
        assert s.result["count"] == 2
        s.query.clear()
        s.party_combo.setCurrentIndex(1)
        assert s.result["count"] == 2 and s.result["value"] == 2 * 500 * 50
        s.currency_combo.setCurrentText("USD")
        assert not s.table.rows and not s.export_button.isEnabled()
        s.reset()
        assert s.result["value"] == 456 and s.result["party"] == "customer"
        s.date_edit.setDate(screen._qdate(D1-dt.timedelta(days=1)))
        assert not s.table.rows
        s.reset()
        SESSION.start({"id": 1}, {s.service.PERM + ".view"})
        s.refresh_list()
        assert not s.export_button.isEnabled()
        SESSION.reload_permissions(set())
        s.table.cellClicked.emit(0, 0)
        assert not s.result and not s.table.rows and len(seen) == 2
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def test_invoice_movements_in_dialog(env, qapp, monkeypatch):
    from app.ui.screens import debt_aging_screen as screen
    first, _ = sell(env, [(env["item"], "4", "100")])
    sell(env, [(env["item2"], "1", "100")], d=D2)
    env["rv"].save_draft(None, receipt(env, "120", [(first, "100")]), post=True)
    s = screen.DebtAgingScreen(DebtAgingService(env["db"]), today=D3)
    try:
        def inspect(dialog):
            table, moves = dialog.findChildren(screen.DataTable)
            assert moves.rows[0]["amount"] == 100 and moves.rows[0]["day"] == D3
            assert moves.rows[0]["doc_no"].startswith("RV-")
            table.select_index(1)
            assert moves.isHidden() and not moves.rows
            table.select_index(0)
            assert not moves.isHidden() and len(moves.rows) == 1

        monkeypatch.setattr(screen.QDialog, "exec", inspect)
        s._details(0, 0)
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("action", ["details", "page"])
def test_sec01_cached_debt(env, remote_reader, monkeypatch, action):
    from app.ui.screens import debt_aging_screen as ui

    end = D1 + dt.timedelta(days=91)
    for customer in ("cust", "cust2"):
        sell(env, [(env["item"], "1", "100")], cust=env[customer], due=D1)
    revoke = remote_reader("rep.debt_aging.view")
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    screen = ui.DebtAgingScreen(DebtAgingService(env["db"]), today=end)
    try:
        assert screen.result["rows"]
        revoke("rep.debt_aging.view")
        monkeypatch.setattr(ui.QDialog, "exec", lambda *_: pytest.fail("stale detail"))
        if action == "details":
            screen._details(0, 0)
        else:
            screen.next_button.click()
        assert screen.result is None and not screen.table.rows
    finally:
        screen.deleteLater()
