import pymupdf
import pytest
from PySide6.QtGui import QPdfWriter
from PySide6.QtWidgets import QFileDialog

from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.purchase_invoice_print_service import PurchaseInvoicePrintService
from app.ui.screens.purchase_invoices_screen import PurchaseInvoicesScreen
from tests.helpers import preview_pages
from tests.test_purchase_invoices import env, qapp, data, line
from tests.test_statement_preview import wait_for


@pytest.fixture
def screen(env, qapp):
    CompanyService(env["db"]).seed_logo()
    s = PurchaseInvoicesScreen(env["service"])
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def open_purchase(s, env, rows, post=True, **kw):
    iid = env["service"].save_draft(None, data(env, rows, **kw), post=post)
    assert s.load(iid) and s.print_button.isEnabled()
    return iid


def test_invoice_amounts_and_exclusions(screen, env):
    s = screen
    assert not s.print_button.isEnabled()
    iid = open_purchase(s, env, [line(env, qty="10", price="100", discount_pct="10")],
                    supplier_invoice_no="SUP-782", discount_amount="50", description="التسليم بموقع المشروع طبقا لأمر التوريد")
    s.show_disc.setChecked(False)
    s.show_wh.setChecked(True)
    page, = preview_pages(s._make_preview())
    for value in ("فاتورة مشتريات", "PUR-2026-", "EGP", "100.00", "50.00", "850.00", "119.00", "969.00",
                  "782", "رقم فاتورة المورد", "مسؤول المشتريات", "خصم الصنف", "خصم الفاتورة", "المبلغ بالحروف"):
        assert value in page, (value, page)
    for label in ("المخزن", "التكلفة", "الربح", "التسليم بموقع", "القاهرة", "تسجيل ضريبي", "الأنظمة الكهربائية"):
        assert label not in page
    dto = PurchaseInvoicePrintService(env["db"]).invoice(iid, s.current_version)
    assert dto["supplier_invoice_no"] == "SUP-782"
    assert "description" not in dto and "supplier_credit_limit" not in dto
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
    open_purchase(screen, env, [line(env, qty="2", price="114", discount_pct="10")],
              currency_code=code, sup=env["usd_sup"], fx_rate=rate, prices_include_vat=True)
    page, = preview_pages(screen._make_preview())
    assert page.count(code)>=2 and "EGP" not in page and "جنيه" not in page
    assert page.count("205.20")>=3 and "25.20" in page and "180.00" in page
    assert "شاملة الضريبة" in page


def test_multi_grouped_and_base_total(screen, env):
    rows = [line(env, qty="2", price="100", currency_code="USD", fx_rate="50", tax_code_id=env["exempt"]),
            line(env, qty="1", price="10", currency_code="EUR", fx_rate="52", tax_code_id=env["exempt"]),
            line(env, qty="1", price="100", currency_code="EGP")]
    open_purchase(screen, env, rows, currency_mode="multi", sup=env["usd_sup"])
    page, = preview_pages(screen._make_preview())
    for term in ("USD", "EUR", "EGP", "200.00", "10.00", "114.00", "10,634.00", "المعادل الإجمالي", "سعر الصرف"):
        assert term in page, page
    assert "324.00" not in page


def test_allocated_discount_rounding(screen, env):
    iid = open_purchase(screen, env, [line(env, qty="1", price="100") for _ in range(3)],
                        discount_amount="1")
    dto = PurchaseInvoicePrintService(env["db"]).invoice(iid, screen.current_version)
    assert [f"{r['header_discount']:.2f}" for r in dto["lines"]] == ["0.33", "0.33", "0.34"]
    page, = preview_pages(screen._make_preview())
    assert page.count("0.33") == 2 and page.count("0.34") == 1
    assert "299.00" in page and "340.85" in page


def test_guards(screen, env, monkeypatch, tmp_path, request):
    s = screen
    iid = open_purchase(s, env, [line(env)])
    view, export = "purch.purchase_invoices.view", "purch.purchase_invoices.export"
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
    iid = open_purchase(screen, env, [line(env, qty="3", price="12.123456")])
    dto = PurchaseInvoicePrintService(env["db"]).invoice(iid, screen.current_version)
    dto.update(supplier_name="المقاولات " * 18+"SUPPLIEREND", supplier_tax_no="400-500-600",
               supplier_invoice_no="R"*40, project_name="توريد " * 28+"PROJECTEND", e_invoice_no="E"*60)
    line0 = dto["lines"][0]
    dto["lines"] = [dict(line0, line_no=i+1, item_code=f"TEST{i:04}",
                         item_name="كابل نحاس " * (500 if i==2 else 5)+f"END{i:04}") for i in range(240)]
    for k in ("gross_amount","line_discount","discount_amount","net_amount","vat_amount","total_amount"):
        dto[k] *= 240
    calls = []
    def load(self, **kw):
        calls.append(kw)
        return dto
    monkeypatch.setattr(PurchaseInvoicePrintService, "invoice", load)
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
            assert all(v in content for v in ("SUPPLIEREND","PROJECTEND","400-500-600"))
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


def test_cash_and_statement(screen, env):
    open_purchase(screen, env, [line(env, qty="2", price="500")], pay_kind="cash",
              source_kind="treasury", treasury_id=env["treasury"])
    page, = preview_pages(screen._make_preview())
    assert "نقدي" in page and "الاستحقاق" not in page and "1,140.00" in page
    open_purchase(screen, env, [line(env, qty="2", price="500")], stock_kind="statement")
    page, = preview_pages(screen._make_preview())
    assert "بيان مشتريات" in page and "بدون ضريبة" in page and "1,000.00" in page


def test_price_snapshot_and_missing_logo(screen, env, monkeypatch):
    open_purchase(screen, env, [line(env, qty="1", price="125.25")])
    req = screen._make_print_request()
    open_purchase(screen, env, [line(env, qty="1", price="205.50")])
    with pymupdf.open(stream=req.build(None, lambda: False)) as pdf:
        assert "125.25" in pdf[0].get_text() and "205.50" not in pdf[0].get_text()
    monkeypatch.setattr(CompanyService, "get_logo", lambda *a: (None, None))
    with pytest.raises(BusinessError, match="شعار"):
        req.build(None, lambda: False)
