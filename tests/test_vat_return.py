"""الإقرار المجمّع على مستندات مرحّلة في قواعد الاختبار المؤقتة."""
import csv
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.security.session import SESSION
from app.services import navigation_service as nav
from app.services.errors import BusinessError, PermissionDenied
from app.services.expense_service import ExpenseService
from app.services.purchase_return_service import PurchaseReturnService
from app.services.sales_return_service import SalesReturnService
from app.services.vat_return_service import VatReturnService
from tests import test_asset_disposals as assets
from tests import test_fake_dispatches as dispatch
from tests.helpers import with_costs
from tests.test_asset_disposals import env as asset_env
from tests.test_cost_differences import D0, D1, D2, D3, env, qapp
from tests.test_expenses import data as expense_data, fund
from tests.test_fake_dispatches import env as dispatch_env
from tests.test_income_statement import entry


def invoice(env, kind, lines, day=D0, post=True, **kw):
    party = {"supplier_id": env["sup"]} if kind == "purchase" else {"customer_id": env["cust"]}
    data = dict(invoice_date=day, due_date=day, currency_code="EGP", warehouse_id=env["main"],
                lines=lines, **party)
    data.update(kw)
    if kind == "sales":
        data = with_costs(env["sales"], data)
    return env[kind].save_draft(None, data, post=post)


def line(env, price, qty=1, code="VAT14"):
    tax = env["db"].fetch_value("SELECT id FROM acc.tax_codes WHERE code=%s", [code])
    return dict(item_id=env["item"], qty=qty, unit_price=price, tax_code_id=tax)


def sample(env):
    db = env["db"]
    invoice(env, "purchase", [line(env, 100, 20), line(env, 70, code="EXEMPT")])
    invoice(env, "sales", [line(env, 200, 8), line(env, 150, code="VAT0"), line(env, 100, code="EXEMPT")], D1)
    common = dict(return_date=D2, warehouse_id=env["main"], currency_code="EGP")
    SalesReturnService(db).save_draft(None, dict(common, customer_id=env["cust"],
                                                 lines=[line(env, 200) | {"unit_cost": 100}]), post=True)
    PurchaseReturnService(db).save_draft(None, dict(common, supplier_id=env["sup"],
                                                    lines=[line(env, 100) | {"unit_cost": 100}]), post=True)
    fund(db)
    ExpenseService(db).save_draft(None, expense_data(db, "50", d=D3, has_vat=True), post=True)
    entry(db, D2, "تسوية يدوية", [("110601", 25, 0), ("110101", 0, 25)])


def test_mixed_codes_and_returns_are_not_duplicated(env):
    sample(env)
    svc = VatReturnService(env["db"])
    r = svc.report(D3)
    assert (r["count"], r["output"], r["input"], r["net"]) == (5, 196, 273, -77)
    assert (r["ledger"], r["gap"], r["state"]) == (-102, -25, "فائض مدخلات")
    assert len(r["review"]) == 1 and r["review"][0]["source_type"] == "manual"
    out, inp = r["panels"]["output"], r["panels"]["input"]
    assert (out[0]["count"], out[0]["taxable"], out[0]["zero"], out[0]["exempt"]) == (1, 1600, 150, 100)
    assert (out[-1]["base"], inp[-1]["base"]) == (1650, 2020)
    assert out[-2]["vat"] == -28 and inp[-2]["vat"] == -14
    assert [d["effect"] for d in out[-1]["records"]] == [224, -28]
    assert [d["effect"] for d in inp[-1]["records"]] == [-280, 14, -7]
    trade = svc.report(D0, scope="trade")
    assert (trade["count"], trade["input"], trade["net"], trade["gap"]) == (4, 266, -70, -32)
    assert len(trade["panels"]["output"]) == 3
    assert {d["source_type"] for d in trade["review"]} == {"expense", "manual"}


def test_dates_unpost_uncoded_and_draft(env):
    db = env["db"]
    svc = VatReturnService(db)
    invoice(env, "purchase", [line(env, 10, 20, None)], date(2026, 2, 28))
    invoice(env, "sales", [line(env, 114)], prices_include_vat=True)
    invoice(env, "sales", [line(env, "100.50")], date(2026, 3, 31))
    invoice(env, "sales", [line(env, 1200)], date(2026, 4, 1))
    invoice(env, "sales", [line(env, 200)], post=False)
    entry(db, D2, "مسودة", [("110101", 50, 0), ("2103", 0, 50)], post=False)
    feb = svc.report(date(2026, 2, 10))
    assert not feb["docs"] and feb["review"][0]["uncoded"] == 200
    r = svc.report(D0)
    assert (r["count"], r["net"], r["gap"]) == (2, Decimal("28.07"), 0)
    assert r["docs"][0]["taxable"] == 100 and not r["review"]
    assert svc.report(date(2026, 4, 15))["net"] == 168
    assert not svc.report(date(2026, 5, 1))["docs"]
    doc = r["docs"][-1]
    version = db.fetch_value("SELECT row_version FROM sales.sales_invoices WHERE id=%s", [doc["source_id"]])
    env["sales"].unpost(doc["source_id"], version)
    assert svc.report(D0)["net"] == 14


def test_multiple_currencies_and_custom_vat_account(env):
    db = env["db"]
    db.execute("INSERT INTO acc.accounts (code, name_ar, parent_id, is_leaf, account_type, nature, "
               "classification, cash_flow) VALUES ('110609', 'ضريبة خاصة', "
               "(SELECT id FROM acc.accounts WHERE code='1106'),true,'asset','dr','current','op')")
    db.execute("UPDATE acc.tax_codes SET purchase_account_id=(SELECT id FROM acc.accounts WHERE code='110609') "
               "WHERE code='VAT14'")
    invoice(env, "purchase", [
        dict(line(env, 100, 2), currency_code="USD", fx_rate="50"),
        dict(line(env, 10), currency_code="EUR", fx_rate="52"),
        dict(line(env, 100), currency_code="EGP")], currency_mode="multi")
    svc = VatReturnService(db)
    r = svc.report(D0)
    assert (r["count"], r["input"], r["gap"]) == (1, Decimal("1486.80"), 0)
    assert r["docs"][0]["accounts"] == "110609"
    assert r["docs"][0]["base"] == 10620 and not r["review"]
    db.execute("UPDATE acc.tax_codes SET purchase_account_id=NULL WHERE code='VAT14'")
    assert "ربط الحساب" in svc.report(D0)["review"][0]["note"]


def test_asset_purchase_and_disposal(asset_env):
    e = asset_env
    asset = assets.add_asset(e, "معدات", has_vat=True)
    svc = VatReturnService(e["db"])
    assert svc.report(D1)["input"] == 5320
    d = e["svc"].save_draft(None, assets.doc(e, (asset, "30000"), has_vat=True))
    e["svc"].post(d, assets.ver(e["svc"], d))
    dec = date(2026, 12, 1)
    assert svc.report(dec)["output"] == 4200
    assert svc.report(dec, "trade")["net"] == 0


def test_dispatch_with_financial_effect_only(dispatch_env):
    e = dispatch_env
    dispatch.to_virtual(e)
    for affects in (False, True):
        e["service"].save_draft(None, dispatch.data(e, [dispatch.line(e)], affects_accounts=affects), post=True)
    r = VatReturnService(e["db"]).report(dispatch.D1)
    assert (r["count"], r["output"]) == (1, 21)


def test_access_and_filters(env):
    from app.ui.screen_registry import SCREEN_FACTORIES
    svc = VatReturnService(env["db"])
    assert "vat_return" in SCREEN_FACTORIES
    SESSION.start({"id": 1}, {svc.PERM + ".export"})
    assert not nav.find_item(nav.menu_tree(SESSION.can), "vat_return")
    with pytest.raises(PermissionDenied):
        svc.report(D1)
    SESSION.reload_permissions({svc.PERM + ".view"})
    assert nav.find_item(nav.menu_tree(SESSION.can), "vat_return")["title"] == "إقرار ضريبة القيمة المضافة"
    with pytest.raises(PermissionDenied):
        svc.require_access(export=True)
    with pytest.raises(BusinessError):
        svc.report(D1, "missing")
    with pytest.raises(BusinessError):
        svc.report(None)


def test_screen_details_and_export(env, qapp, tmp_path, monkeypatch):
    from app.ui.screens import vat_return_screen as ui
    from app.ui.screens import control_reconciliation_screen as details
    sample(env)
    monkeypatch.setattr(details, "PAGE_SIZE", 1)
    svc = VatReturnService(env["db"])
    screen = ui.VatReturnScreen(svc, today=D3)
    screen.setAttribute(ui.Qt.WA_DontShowOnScreen)
    screen.resize(1366, 690)
    screen.show()
    qapp.processEvents()
    try:
        assert not env["shown"], env["shown"]
        assert screen.tables["input"].rowCount() == screen.table.rowCount() == 6
        assert "77.00" in screen.equation.text()
        seen = []

        def inspect(dialog):
            tabs = dialog.findChild(ui.QTabWidget)
            page = tabs.widget(0)
            seen.append(page.records[0]["source_type"])
            if len(page.records) > 1:
                page.next.click()
                assert page.page == 2
            assert tabs.widget(1).records == page.records

        monkeypatch.setattr(ui.QDialog, "exec", inspect)
        screen.table.cellClicked.emit(5, 0)
        screen.tables["input"].cellClicked.emit(1, 0)
        screen.review_button.click()
        assert seen == ["sales_invoice", "expense", "manual"]
        screen.set_column_visible("exempt", False)
        assert all(t.isColumnHidden(4) for t in screen.tables.values())
        screen.next_button.click()
        assert screen.result["count"] == 0 and not screen.export_button.isEnabled()
        screen.previous.click()
        screen.scope_combo.setCurrentIndex(1)
        assert screen.result["net"] == -70 and screen.table.rowCount() == 3
        screen.reset()
        assert screen.result["net"] == -77 and screen.review_button.isVisible()
        path = tmp_path / "vat.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        screen.export_button.click()
        assert path.exists(), env["shown"]
        book = load_workbook(path)
        assert book.sheetnames == ["إقرار الشهر", "المستندات", "المراجعة"]
        assert "معفى" not in [cell.value for cell in book.active[1]]
        assert book["المستندات"].max_row == 6 and book["المراجعة"].max_row == 2
        assert sum(row[-1].value for row in list(book["المستندات"].rows)[1:]) == -77
        book.close()
        path = tmp_path / "vat.csv"
        screen.result["docs"][0]["description"] = "=1+2"
        screen.export_button.click()
        with path.open(encoding="utf-8-sig") as stream:
            rows = list(csv.reader(stream))
        assert len(rows) == 6 and rows[1][2] == "'=1+2"
        SESSION.start({"id": 1}, {svc.PERM + ".view"})
        screen.refresh_list()
        assert not screen.export_button.isEnabled()
        SESSION.reload_permissions(set())
        screen.refresh_list()
        assert screen.result is None and all(not t.rows for t in screen.tables.values())
    finally:
        screen.close()
        screen.deleteLater()
        qapp.processEvents()


def test_return_in_later_month_does_not_change_original(env):
    db = env["db"]
    svc = VatReturnService(db)
    invoice(env, "purchase", [line(env, 100, 4)])
    invoice(env, "sales", [line(env, 200, 2)], D1)
    assert svc.report(D0)["state"] == "متعادل"
    april = date(2026, 4, 1)
    SalesReturnService(db).save_draft(None, dict(
        return_date=april, warehouse_id=env["main"], currency_code="EGP",
        customer_id=env["cust"],
                                                 lines=[line(env, 200) | {"unit_cost": 100}]), post=True)
    march = svc.report(D3)
    assert (march["output"], march["input"], march["net"]) == (56, 56, 0)
    result = svc.report(april)
    assert (result["output"], result["input"], result["net"]) == (-28, 0, -28)
    assert not result["docs"][0]["exempt"].is_signed()


def test_different_rates_discount_and_uncoded_line(env):
    db = env["db"]
    db.execute("INSERT INTO acc.tax_codes(code,name_ar,kind,rate,applies_to) "
               "VALUES ('VAT5','تجربة','add',5,'both')")
    invoice(env, "purchase", [dict(line(env, 200), discount_pct=10),
                               line(env, 100, code="VAT5"), line(env, 90, code=None)])
    r = VatReturnService(db).report(D0)
    assert r["rates"] == [5, 14]
    assert (r["count"], r["input"], r["gap"]) == (1, Decimal("30.20"), 0)
    assert r["docs"][0]["base"] == 280 and r["review"][0]["uncoded"] == 90
    assert r["docs"][0]["exempt"] == r["docs"][0]["zero"] == 0


def test_sec01_vat_detail_tab(env, qapp, remote_reader, monkeypatch):
    from app.ui.screens import vat_return_screen as ui

    sample(env)
    svc = VatReturnService(env["db"])
    revoke = remote_reader(svc.PERM + ".view")
    screen = ui.VatReturnScreen(svc, today=D3)
    seen = []

    def inspect(dialog):
        tabs = dialog.findChild(ui.QTabWidget)
        assert tabs.widget(0).records
        revoke()
        tabs.setCurrentIndex(1)
        assert all(not tabs.widget(i).table.rows for i in range(tabs.count()))
        seen.append(True)

    try:
        monkeypatch.setattr(ui.QDialog, "exec", inspect)
        screen._review()
        assert seen and screen.result is None
    finally:
        screen.deleteLater()
