from decimal import Decimal


import pymupdf
import pytest
from PySide6.QtGui import QPdfWriter
from PySide6.QtWidgets import QFileDialog

from app.printing.amount_words import amount_words

from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.sales_invoice_print_service import SalesInvoicePrintService
from app.ui.screens.sales_invoices_screen import SalesInvoicesScreen
from tests.helpers import preview_pages
from tests.test_sales_invoices import env, qapp, buy, data, line
from tests.test_statement_preview import wait_for


@pytest.fixture
def screen(env, qapp):
    CompanyService(env["db"]).seed_logo()
    s = SalesInvoicesScreen(env["service"])
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def open_sale(s, env, rows, post=True, **kw):
    iid = env["service"].save_draft(None, data(env, rows, **kw), post=post)
    assert s.load(iid) and s.print_button.isEnabled()
    return iid


def test_invoice_amounts_and_exclusions(screen, env):
    s = screen
    assert not s.print_button.isEnabled()
    buy(env, qty="20")
    iid = open_sale(s, env, [line(env, qty="10", price="100", discount_pct="10")],
                    discount_amount="50", description="التسليم بموقع المشروع طبقا لأمر التوريد")
    s.show_disc.setChecked(False)
    s.show_wh.setChecked(True)
    page, = preview_pages(s._make_preview())
    for value in ("فاتورة مبيعات", "INV-2026-", "EGP", "100.00", "50.00", "850.00", "119.00", "969.00",
                  "خصم الصنف", "خصم الفاتورة", "المبلغ بالحروف"):
        assert value in page, (value, page)
    for label in ("المخزن", "التكلفة", "الربح", "التسليم بموقع", "القاهرة", "تسجيل ضريبي", "الأنظمة الكهربائية"):
        assert label not in page
    dto = SalesInvoicePrintService(env["db"]).invoice(iid, s.current_version)
    assert "description" not in dto and "customer_credit_limit" not in dto
    assert not any("warehouse" in k or "cost" in k for k in dto["lines"][0])
    req = s._make_print_request()
    env["service"].unpost(iid)
    with pytest.raises(BusinessError, match="اتغيّرت"):
        req.build(None, lambda: False)
    s.load(iid)
    assert "مسودة" in preview_pages(s._make_preview())[0]
    s.edit_record()
    assert not s.print_button.isEnabled()


@pytest.mark.parametrize("code,rate", [("USD", "50"), ("EUR", "52")])
def test_foreign_total_and_vat_included(screen, env, code, rate):
    buy(env)
    open_sale(screen, env, [line(env, qty="2", price="114", discount_pct="10")],
              currency_code=code, cust=env["usd_cust"], fx_rate=rate, prices_include_vat=True)
    page, = preview_pages(screen._make_preview())
    assert page.count(code)>=2 and "EGP" not in page and "جنيه" not in page
    assert page.count("205.20")>=3 and "25.20" in page and "180.00" in page
    assert "شاملة الضريبة" in page


def test_multi_grouped_and_base_total(screen, env):
    buy(env)
    rows = [line(env, qty="2", price="100", currency_code="USD", fx_rate="50", tax_code_id=env["vat0"]),
            line(env, price="10", currency_code="EUR", fx_rate="52", tax_code_id=env["vat0"]),
            line(env, price="100", currency_code="EGP")]
    open_sale(screen, env, rows, currency_mode="multi", cust=env["usd_cust"])
    page, = preview_pages(screen._make_preview())
    for term in ("USD", "EUR", "EGP", "200.00", "10.00", "114.00", "10,634.00", "المعادل الإجمالي", "سعر الصرف"):
        assert term in page, page
    assert "324.00" not in page


def test_guards(screen, env, monkeypatch, tmp_path, request):
    s = screen
    buy(env)
    iid = open_sale(s, env, [line(env)])
    view, export = "sales.sales_invoices.view", "sales.sales_invoices.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    s = type(screen)(env["service"])
    request.addfinalizer(s.deleteLater)
    assert s.load(iid)
    req = s._make_print_request()
    dlg = s._make_preview()
    try:
        wait_for(lambda: not dlg.is_building)
        path = tmp_path/"blocked.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
        SESSION.reload_permissions({view})
        dlg.save_pdf()
        assert dlg.cancelled.is_set() and not path.exists()
    finally:
        dlg.reject()
        dlg.deleteLater()
    for rights in ({view}, {export}):
        SESSION.reload_permissions(rights)
        s.update_extra_buttons()
        assert not s.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            req.build(None, lambda: False)
    SESSION.reload_permissions({view, export})
    monkeypatch.setattr(CompanyService, "get_logo", lambda *a: (None, None))
    failed = s._make_preview()
    wait_for(lambda: failed.cancelled.is_set())
    assert not failed.output_allowed() and "شعار" in env["shown"].pop()
    failed.deleteLater()


def test_wrap_batches_and_print(screen, env, monkeypatch, tmp_path):
    buy(env)
    iid = open_sale(screen, env, [line(env, qty="3", price="12.123456")])
    dto = SalesInvoicePrintService(env["db"]).invoice(iid, screen.current_version)
    dto.update(customer_name="المقاولات " * 18+"CLIENTEND", customer_tax_no="400-500-600",
               customer_ref="R"*40, project_name="توريد " * 28+"PROJECTEND", e_invoice_no="E"*60)
    line0 = dto["lines"][0]
    dto["lines"] = [dict(line0, line_no=i+1, item_code=f"TEST{i:04}",
                         item_name="كابل نحاس " * (500 if i==2 else 5)+f"END{i:04}") for i in range(240)]
    for k in ("gross_amount","line_discount","discount_amount","net_amount","vat_amount","total_amount"):
        dto[k] *= 240
    calls = []
    def load(self, **kw):
        calls.append(kw)
        return dto
    monkeypatch.setattr(SalesInvoicePrintService, "invoice", load)
    dlg = screen._make_preview()
    paths = []
    def device(n):
        paths.append(tmp_path/f"part{n}.pdf")
        writer = QPdfWriter(str(paths[-1]))
        writer.setResolution(96)
        return writer
    try:
        dlg.start_print(device)
        wait_for(lambda: not dlg.factory and not dlg.is_building)
        assert dlg.pages == dlg.sent and len(paths)>2 and len(calls)==1
        assert dlg.done_rows==dlg.total_rows==240
        saved = tmp_path/"full.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        dlg.save_pdf()
        with pymupdf.open(saved) as pdf, pymupdf.open(dlg.store.parts[0][0]) as first:
            assert len(pdf)==dlg.pages and first[0].get_pixmap().samples == pdf[0].get_pixmap().samples
            assert all(p.get_images() and 841<p.rect.width<843 for p in pdf)
            content="".join(p.get_text() for p in pdf)
            assert content.count("12.123456")==240
            assert all(f"END{i:04}" in content for i in range(240))
            assert all(v in content for v in ("CLIENTEND","PROJECTEND","400-500-600"))
            assert f"{dto['total_amount']:,.2f}" in pdf[-1].get_text()
        for path, (_, count, _) in zip(paths, dlg.parts, strict=True):
            with pymupdf.open(path) as printed:
                assert len(printed)==count
        paths.clear()
        dlg.start_print(device)
        dlg.send_page()
        dlg.stop.click()
        assert dlg.sent==1 and len(paths)==1 and not dlg.pump.isActive()
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_wording():
    assert "أربعة وخمسون ألف وسبعمائة وعشرون" in amount_words(Decimal("54720"))
    assert "خمسة وعشرون من مائة" in amount_words(Decimal("0.25"))


def test_cash_and_statement(screen, env):
    buy(env)
    open_sale(screen, env, [line(env, qty="2", price="500")], cust=env["cash_cust"], pay_kind="cash",
              source_kind="treasury", treasury_id=env["treasury"])
    page, = preview_pages(screen._make_preview())
    assert "نقدي" in page and "الاستحقاق" not in page and "1,140.00" in page
    buy(env, kind="statement")
    open_sale(screen, env, [line(env, qty="2", price="500")], stock_kind="statement")
    page, = preview_pages(screen._make_preview())
    assert "بيان مبيعات" in page and "بدون ضريبة" in page and "1,000.00" in page


def test_price_snapshot_and_missing_logo(screen, env, monkeypatch):
    buy(env)
    open_sale(screen, env, [line(env, price="125.25")])
    req = screen._make_print_request()
    open_sale(screen, env, [line(env, price="205.50")])
    with pymupdf.open(stream=req.build(None, lambda: False)) as pdf:
        assert "125.25" in pdf[0].get_text() and "205.50" not in pdf[0].get_text()
    monkeypatch.setattr(CompanyService, "get_logo", lambda *a: (None, None))
    with pytest.raises(BusinessError, match="شعار"):
        req.build(None, lambda: False)


def test_sec01_cost_revoked_in_save_dialog(screen, env, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    from app.database.db import Database
    from app.repositories.security_repository import SecurityRepository
    from app.services.auth_service import AuthService
    from app.services.user_service import UserService
    from app.ui.common import messages
    from app.ui.screens.sales_invoices_screen import HEADERS, C_COST, C_PROFIT

    db = env["db"]
    buy(env)
    iid = open_sale(screen, env, [line(env)])
    repo = SecurityRepository(db)
    uid = UserService(db).create_user({"username": "salesreader"}, "pw")
    ids = {p["permission_code"]: p["id"] for p in repo.list_permissions()}
    for action in ("view", "export", "show_cost"):
        repo.set_user_permission(uid, ids["sales.sales_invoices." + action], True)
    assert AuthService(db).login("salesreader", "pw").ok
    assert not screen.load(iid)  # شاشة الجلسة القديمة ماتنتقلش للمستخدم الجديد
    screen = SalesInvoicesScreen(env["service"])
    assert screen.load(iid) and not screen.lines_table.isColumnHidden(C_COST)
    path = tmp_path / "sale.xlsx"
    other = Database(db.settings)

    def choose(*args):
        SecurityRepository(other).set_user_permission(uid, ids["sales.sales_invoices.show_cost"], False)
        return str(path), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose)
    monkeypatch.setattr(messages, "info", lambda *a: None)
    try:
        screen.export_excel()
        headers = [c.value for c in load_workbook(path).active[1]]
        assert HEADERS[C_COST] not in headers and HEADERS[C_PROFIT] not in headers
        assert screen.lines_table.isColumnHidden(C_COST)
        other.execute("UPDATE sec.app_users SET is_active=false WHERE id=%s", [uid])
        with pytest.raises(PermissionDenied):
            env["service"].get_invoice(iid)
    finally:
        other.close()
        screen.deleteLater()
